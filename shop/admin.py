from django.contrib import admin
from .models import Brand, Category, CustomerProfile, Phone, Order
from .masking import mask_email, mask_coupon


@admin.register(Brand)
class BrandAdmin(admin.ModelAdmin):
    list_display = ('name', 'country')
    search_fields = ('name', 'country')


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'icon')
    search_fields = ('name',)


@admin.register(Phone)
class PhoneAdmin(admin.ModelAdmin):
    list_display = ('name', 'brand', 'category', 'price', 'stock', 'in_stock', 'rating')
    list_filter = ('brand', 'category', 'in_stock')
    search_fields = ('name', 'brand__name', 'category__name')


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'masked_email', 'phone', 'quantity', 'status', 'created_at')
    list_filter = ('status', 'created_at')
    search_fields = ('user__username', 'phone__name')

    @admin.display(description='Email')
    def masked_email(self, obj):
        # Customer email is personal data: never shown in full in the admin list.
        return mask_email(obj.user.email)


@admin.register(CustomerProfile)
class CustomerProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'masked_email', 'wheel_used', 'reward_type',
                    'masked_coupon', 'free_shipping')
    search_fields = ('user__username',)

    @admin.display(description='Email')
    def masked_email(self, obj):
        return mask_email(obj.user.email)

    @admin.display(description='Coupon')
    def masked_coupon(self, obj):
        return mask_coupon(obj.coupon_code)
