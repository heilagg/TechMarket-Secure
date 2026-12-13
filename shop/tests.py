"""Security regression tests. They run in CI on every pull request."""
import os
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, TestCase
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from techmarket_project.settings import secret

from .models import Brand, Category, Order, Phone

PASSWORD = "Str0ng!Passw0rd"


class OrderApiSecurityTests(TestCase):
    def setUp(self):
        brand = Brand.objects.create(name="TestBrand")
        category = Category.objects.create(name="Phones")
        self.phone = Phone.objects.create(name="X1", brand=brand, category=category, price="100.00")
        self.alice = User.objects.create_user("alice", password=PASSWORD)
        self.bob = User.objects.create_user("bob", password=PASSWORD)
        self.admin = User.objects.create_user("shopadmin", password=PASSWORD, is_staff=True)
        self.alice_order = Order.objects.create(user=self.alice, phone=self.phone, quantity=1)
        self.client = APIClient()

    def auth(self, user):
        access = RefreshToken.for_user(user).access_token
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

    # --- Authentication (JWT) ---
    def test_orders_require_authentication(self):
        self.assertEqual(self.client.get("/api/orders/").status_code, 401)

    def test_jwt_login_returns_access_and_refresh_tokens(self):
        response = self.client.post("/api/token/", {"username": "alice", "password": PASSWORD}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.json())
        self.assertIn("refresh", response.json())

    def test_jwt_login_with_wrong_password_is_rejected(self):
        response = self.client.post("/api/token/", {"username": "alice", "password": "wrong"}, format="json")
        self.assertEqual(response.status_code, 401)
        self.assertNotIn("access", response.json())

    def test_access_token_is_short_lived(self):
        self.assertLessEqual(settings.SIMPLE_JWT["ACCESS_TOKEN_LIFETIME"], timedelta(minutes=15))

    def test_old_non_expiring_drf_token_is_not_accepted(self):
        token, _ = Token.objects.get_or_create(user=self.alice)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        self.assertEqual(self.client.get("/api/orders/").status_code, 401)

    def test_passwords_are_hashed_with_argon2id(self):
        self.assertTrue(self.alice.password.startswith("argon2$argon2id$"))

    # --- Authorization: object ownership (IDOR) ---
    def test_user_sees_only_own_orders(self):
        self.auth(self.bob)
        response = self.client.get("/api/orders/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_idor_other_users_order_is_not_accessible(self):
        self.auth(self.bob)
        url = f"/api/orders/{self.alice_order.id}/"
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.put(url, {"quantity": 2}, format="json").status_code, 404)
        self.assertEqual(self.client.delete(url).status_code, 404)
        self.assertTrue(Order.objects.filter(pk=self.alice_order.pk).exists())

    def test_order_owner_cannot_be_spoofed(self):
        self.auth(self.bob)
        response = self.client.post(
            "/api/orders/", {"phone": self.phone.id, "quantity": 1, "user": self.alice.id}, format="json"
        )
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Order.objects.get(pk=response.json()["id"]).user, self.bob)

    # --- Authorization: roles (admin endpoint) ---
    def test_admin_orders_requires_login(self):
        self.assertEqual(self.client.get("/api/admin/orders/").status_code, 401)

    def test_admin_orders_forbidden_for_customer(self):
        self.auth(self.alice)
        self.assertEqual(self.client.get("/api/admin/orders/").status_code, 403)

    def test_admin_orders_allowed_for_admin(self):
        self.auth(self.admin)
        response = self.client.get("/api/admin/orders/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)

    # --- Business logic (fixed by PR #3, kept as regression tests) ---
    def test_customer_cannot_change_order_status(self):
        self.auth(self.alice)
        self.client.put(f"/api/orders/{self.alice_order.id}/", {"status": "delivered"}, format="json")
        self.alice_order.refresh_from_db()
        self.assertEqual(self.alice_order.status, "pending")

    def test_zero_quantity_order_is_rejected(self):
        self.auth(self.alice)
        response = self.client.post("/api/orders/", {"phone": self.phone.id, "quantity": 0}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_quantity_above_stock_is_rejected(self):
        self.auth(self.alice)
        response = self.client.post(
            "/api/orders/", {"phone": self.phone.id, "quantity": self.phone.stock + 1}, format="json"
        )
        self.assertEqual(response.status_code, 400)


class CatalogAndRedirectSecurityTests(TestCase):
    def setUp(self):
        brand = Brand.objects.create(name="RegressionBrand")
        category = Category.objects.create(name="RegressionCategory")
        self.phone = Phone.objects.create(
            name="Regression Phone",
            brand=brand,
            category=category,
            price="100.00",
        )
        self.user = User.objects.create_user(
            username="redirect_test",
            password=PASSWORD,
        )

    def test_malformed_catalog_filters_do_not_cause_server_errors(self):
        for query in (
            "?min_price=abc",
            "?category=x",
            "?brand=not-a-number",
            "?max_price=NaN",
        ):
            with self.subTest(query=query):
                response = self.client.get("/catalog/" + query)
                self.assertEqual(response.status_code, 200)
                self.assertIn(self.phone, response.context["page_obj"].object_list)

    def test_login_rejects_external_redirect(self):
        response = self.client.post(
            "/login/?next=https%3A%2F%2Fevil.example%2Fphish",
            {"username": "redirect_test", "password": PASSWORD},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/")

    def test_login_allows_internal_redirect(self):
        response = self.client.post(
            "/login/?next=%2Fcatalog%2F",
            {"username": "redirect_test", "password": PASSWORD},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/catalog/")


class SecretProvisioningTests(SimpleTestCase):
    """Secrets can come from NAME_FILE (file provisioning) or NAME (env provisioning)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "demo_secret"
        self.path.write_text("value-from-file\n", encoding="utf-8")
        self.path.chmod(0o600)

    def test_reads_secret_from_file(self):
        with mock.patch.dict(os.environ, {"DEMO_SECRET_FILE": str(self.path)}, clear=False):
            os.environ.pop("DEMO_SECRET", None)
            self.assertEqual(secret("DEMO_SECRET"), "value-from-file")

    def test_reads_secret_from_env(self):
        with mock.patch.dict(os.environ, {"DEMO_SECRET": "value-from-env"}, clear=False):
            os.environ.pop("DEMO_SECRET_FILE", None)
            self.assertEqual(secret("DEMO_SECRET"), "value-from-env")

    def test_both_sources_is_a_configuration_error(self):
        env = {"DEMO_SECRET": "a", "DEMO_SECRET_FILE": str(self.path)}
        with mock.patch.dict(os.environ, env, clear=False), self.assertRaises(ImproperlyConfigured):
            secret("DEMO_SECRET")

    def test_missing_required_secret_fails_closed(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DEMO_SECRET", None)
            os.environ.pop("DEMO_SECRET_FILE", None)
            with self.assertRaises(ImproperlyConfigured):
                secret("DEMO_SECRET", required=True)

    def test_world_readable_secret_file_warns(self):
        self.path.chmod(0o644)
        with mock.patch.dict(os.environ, {"DEMO_SECRET_FILE": str(self.path)}, clear=False):
            os.environ.pop("DEMO_SECRET", None)
            with self.assertWarns(UserWarning):
                secret("DEMO_SECRET")

    def test_jwt_signing_key_is_configured(self):
        self.assertTrue(settings.SIMPLE_JWT["SIGNING_KEY"])


class KeycloakAuthTests(TestCase):
    """Keycloak (OIDC) bearer tokens: signature, issuer, expiry, client and role mapping."""
    ISSUER = "http://kc.test/realms/techmarket"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from cryptography.hazmat.primitives.asymmetric import rsa
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        cls.other_key = rsa.generate_private_key(public_exponent=65537, key_size=3072)

    def setUp(self):
        import time
        from types import SimpleNamespace
        self.now = int(time.time())
        pub = self.key.public_key()
        fake = SimpleNamespace(get_signing_key_from_jwt=lambda token: SimpleNamespace(key=pub))
        patches = [
            mock.patch("shop.keycloak_auth._client", return_value=fake),
            self.settings(KEYCLOAK_ISSUER=self.ISSUER, KEYCLOAK_CLIENT_ID="techmarket-web"),
        ]
        for p in patches:
            p.__enter__()
            self.addCleanup(p.__exit__, None, None, None)
        self.client = APIClient()

    def token(self, key=None, **overrides):
        import jwt
        claims = {"iss": self.ISSUER, "sub": "u-1", "azp": "techmarket-web", "iat": self.now,
                  "exp": self.now + 300, "preferred_username": "alice", "roles": ["customer"]}
        claims.update(overrides)
        return jwt.encode(claims, key or self.key, algorithm="RS256")

    def get(self, token):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        return self.client.get("/api/orders/")

    def test_valid_token_is_accepted_and_user_created(self):
        self.assertEqual(self.get(self.token()).status_code, 200)
        user = User.objects.get(username="kc_u-1")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.has_usable_password())

    def test_admin_role_gives_staff_but_never_superuser(self):
        self.assertEqual(self.get(self.token(roles=["shop-admin"])).status_code, 200)
        user = User.objects.get(username="kc_u-1")
        self.assertTrue(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_customer_cannot_use_admin_endpoint(self):
        self.assertEqual(self.get(self.token()).status_code, 200)
        self.assertEqual(self.client.get("/api/admin/orders/").status_code, 403)

    def test_keycloak_name_cannot_take_over_local_account(self):
        User.objects.create_user("alice", password=PASSWORD, is_staff=True)
        self.get(self.token(preferred_username="alice"))
        self.assertFalse(User.objects.get(username="kc_u-1").is_staff)

    def test_token_signed_with_foreign_key_is_rejected(self):
        self.assertEqual(self.get(self.token(key=self.other_key)).status_code, 401)

    def test_expired_token_is_rejected(self):
        self.assertEqual(self.get(self.token(exp=self.now - 3600, iat=self.now - 4000)).status_code, 401)

    def test_token_for_another_client_is_rejected(self):
        self.assertEqual(self.get(self.token(azp="some-other-app")).status_code, 401)

    def test_unsigned_token_is_rejected(self):
        import base64
        import json

        def part(data):
            return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

        claims = {"iss": self.ISSUER, "sub": "evil", "azp": "techmarket-web", "iat": self.now,
                  "exp": self.now + 300, "roles": ["shop-admin"]}
        token = f"{part({'alg': 'none', 'typ': 'JWT'})}.{part(claims)}."
        self.assertEqual(self.get(token).status_code, 401)

    def test_hs256_algorithm_confusion_is_rejected(self):
        import secrets

        import jwt
        claims = {"iss": self.ISSUER, "sub": "evil", "azp": "techmarket-web", "iat": self.now,
                  "exp": self.now + 300, "roles": ["shop-admin"]}
        forged = jwt.encode(claims, secrets.token_urlsafe(48), algorithm="HS256")
        self.assertEqual(self.get(forged).status_code, 401)

    def test_local_simplejwt_still_works(self):
        user = User.objects.create_user("bob", password=PASSWORD)
        self.assertEqual(self.get(str(RefreshToken.for_user(user).access_token)).status_code, 200)

    def test_disabled_when_issuer_not_configured(self):
        with self.settings(KEYCLOAK_ISSUER=""):
            self.assertEqual(self.get(self.token()).status_code, 401)
