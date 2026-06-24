import io
import openpyxl
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
from openpyxl.utils import get_column_letter

from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.contrib import messages
from django.core.mail import EmailMessage

from rest_framework import viewsets, views, response, permissions
from .models import Product, Category, Manufacturer, Cart, CartItem, Order
from .serializers import (
    ProductSerializer, CategorySerializer, ManufacturerSerializer, 
    CartSerializer, CartItemSerializer, UserSerializer
)

# ==================== ОБЫЧНЫЕ HTML СТРАНИЦЫ ====================

def index(request):
    popular_products = Product.objects.all().order_by('-id')[:6]  # Последние 6 товаров
    categories = Category.objects.all()
    return render(request, 'shop/index.html', {
        'popular_products': popular_products,
        'categories': categories
    })

def product_list(request):
    products = Product.objects.all()
    categories = Category.objects.all()
    manufacturers = Manufacturer.objects.all()

    # Фильтрация
    category_id = request.GET.get('category')
    manufacturer_id = request.GET.get('manufacturer')
    query = request.GET.get('q')

    if category_id:
        products = products.filter(category_id=category_id)
    if manufacturer_id:
        products = products.filter(manufacturer_id=manufacturer_id)
    if query:
        products = products.filter(Q(name__icontains=query) | Q(description__icontains=query))

    return render(request, 'shop/product_list.html', {
        'products': products,
        'categories': categories,
        'manufacturers': manufacturers,
    })

def product_detail(request, pk):
    product = get_object_or_404(Product, pk=pk)
    return render(request, 'shop/product_detail.html', {'product': product})

# ==================== ЛИЧНЫЙ КАБИНЕТ ====================

@login_required
def profile_view(request):
    # Разграничение: админ видит все заказы, обычный юзер — только свои
    if request.user.is_staff:
        orders = Order.objects.all().order_by('-created_at')
    else:
        orders = Order.objects.filter(user=request.user).order_by('-created_at')
    return render(request, 'shop/profile.html', {'orders': orders})

# ==================== РАБОТА С КОРЗИНОЙ ====================

@login_required
def cart_view(request):
    cart, created = Cart.objects.get_or_create(user=request.user)
    return render(request, 'shop/cart.html', {'cart': cart})

@login_required
def add_to_cart(request, product_id):
    product = get_object_or_404(Product, id=product_id)
    cart, created = Cart.objects.get_or_create(user=request.user)
    cart_item, item_created = CartItem.objects.get_or_create(cart=cart, product=product, defaults={'quantity': 1})
    
    if not item_created:
        if cart_item.quantity + 1 <= product.stock_quantity:
            cart_item.quantity += 1
            cart_item.save()
        else:
            messages.error(request, f'Нельзя добавить больше, чем есть на складе ({product.stock_quantity} шт.)')
    return redirect('cart_view')

@login_required
def update_cart(request, item_id):
    item = get_object_or_404(CartItem, id=item_id, cart__user=request.user)
    if request.method == 'POST':
        quantity = int(request.POST.get('quantity', 1))
        if quantity <= item.product.stock_quantity:
            item.quantity = quantity
            item.save()
        else:
            messages.error(request, f'Доступно только {item.product.stock_quantity} шт.')
    return redirect('cart_view')

@login_required
def remove_from_cart(request, item_id):
    item = get_object_or_404(CartItem, id=item_id, cart__user=request.user)
    item.delete()
    return redirect('cart_view')

# ==================== ОФОРМЛЕНИЕ ЗАКАЗА И ГЕНЕРАЦИЯ ЧЕКА ====================

@login_required
def checkout(request):
    cart, created = Cart.objects.get_or_create(user=request.user)
    cart_items = cart.cartitem_set.all()
    
    total_price = sum(item.product.price * item.quantity for item in cart_items)

    if not cart_items:
        messages.error(request, "Ваша корзина пуста. Добавьте товары перед оформлением!")
        return redirect('product_list')

    if request.method == 'POST':
        address = request.POST.get('address')
        phone = request.POST.get('phone')
        user_email = request.user.email if request.user.email else 'customer@example.com'

        # === ГЕНЕРАЦИЯ КРАСИВОГО ЧЕКА В EXCEL ===
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Чек заказа"
        ws.views.sheetView[0].showGridLines = True
        
        font_title = Font(name='Arial', size=16, bold=True, color='1F4E78')
        font_header = Font(name='Arial', size=11, bold=True, color='FFFFFF')
        font_body = Font(name='Arial', size=11)
        font_bold = Font(name='Arial', size=11, bold=True)
        
        fill_header = PatternFill(start_color='1F4E78', end_color='1F4E78', fill_type='solid')
        fill_total = PatternFill(start_color='EAEAEA', end_color='EAEAEA', fill_type='solid')
        
        align_center = Alignment(horizontal='center', vertical='center')
        align_right = Alignment(horizontal='right', vertical='center')
        align_left = Alignment(horizontal='left', vertical='center')
        
        thin_side = Side(border_style="thin", color="D9D9D9")
        border_all = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

        ws['A1'] = "ЭЛЕКТРОННЫЙ ЧЕК — TECHSHOP"
        ws['A1'].font = font_title
        ws.merge_cells('A1:D1')
        ws.row_dimensions[1].height = 35
        ws['A1'].alignment = align_center
        
        ws['A3'] = f"Покупатель: {request.user.username}"
        ws['A4'] = f"Телефон: {phone}"
        ws['A5'] = f"Адрес доставки: {address}"
        for row in ['A3', 'A4', 'A5']:
            ws[row].font = font_body
            
        headers = ["Товар", "Цена (руб.)", "Количество", "Сумма (руб.)"]
        ws.append([])
        ws.append(headers)
        
        ws.row_dimensions[7].height = 25
        for col_num, header in enumerate(headers, 1):
            cell = ws.cell(row=7, column=col_num)
            cell.font = font_header
            cell.fill = fill_header
            cell.alignment = align_center
            cell.border = border_all
            
        current_row = 8
        for item in cart_items:
            item_total = item.product.price * item.quantity
            ws.append([item.product.name, float(item.product.price), item.quantity, float(item_total)])
            
            ws.cell(row=current_row, column=1).alignment = align_left
            ws.cell(row=current_row, column=2).alignment = align_right
            ws.cell(row=current_row, column=3).alignment = align_center
            ws.cell(row=current_row, column=4).alignment = align_right
            
            for col_num in range(1, 5):
                c = ws.cell(row=current_row, column=col_num)
                c.font = font_body
                c.border = border_all
                
            current_row += 1
            
        ws.append([])
        ws.append(["", "", "ИТОГО:", float(total_price)])
        
        total_row = current_row + 1
        ws.row_dimensions[total_row].height = 22
        
        for col_num in [3, 4]:
            c = ws.cell(row=total_row, column=col_num)
            c.font = font_bold
            c.fill = fill_total
            c.border = border_all
            if col_num == 4:
                c.alignment = align_right

        for col in ws.columns:
            max_len = max(len(str(cell.value or '')) for cell in col)
            col_letter = get_column_letter(col[0].column)
            ws.column_dimensions[col_letter].width = max(max_len + 3, 14)

        excel_file = io.BytesIO()
        wb.save(excel_file)
        excel_file.seek(0)

        # === ОТПРАВКА EMAIL ===
        subject = f"Ваш заказ в TechShop успешно оформлен! Чек №{cart.id}"
        body = f"Здравствуйте, {request.user.username}!\n\nБлагодарим вас за выбор нашего магазина. Детали заказа и электронный чек находятся во вложении.\n\nИтоговая сумма: {total_price} руб.\nАдрес доставки: {address}"
        
        email = EmailMessage(
            subject=subject, body=body, from_email='noreply@techshop.local', to=[user_email],
        )
        email.attach(
            f'receipt_order_{cart.id}.xlsx', 
            excel_file.read(), 
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        email.send()

        # Создаем реальный объект заказа в БД для истории
        Order.objects.create(
            user=request.user,
            total_price=total_price,
            address=address,
            phone=phone,
            status='new'
        )

        # Списание остатков со склада и очистка корзины
        for item in cart_items:
            item.product.stock_quantity -= item.quantity
            item.product.save()
        
        cart_items.delete() 
        
        messages.success(request, "Заказ успешно оформлен! Чек отправлен на ваш Email.")
        return render(request, 'shop/success.html', {'total_price': total_price})

    return render(request, 'shop/checkout.html', {'cart_items': cart_items, 'total_price': total_price, 'cart': cart})


# ==================== Django REST Framework API ====================

class MeView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        serializer = UserSerializer(request.user)
        return response.Response(serializer.data)

    def patch(self, request):
        user = request.user
        profile_data = request.data.get('profile', {})
        profile = user.profile
        profile.full_name = profile_data.get('full_name', profile.full_name)
        profile.phone = profile_data.get('phone', profile.phone)
        profile.address = profile_data.get('address', profile.address)
        profile.save()
        return response.Response(UserSerializer(user).data)

class ProductViewSet(viewsets.ModelViewSet):
    queryset = Product.objects.all()
    serializer_class = ProductSerializer

    def get_permissions(self):
        if self.action in ['list', 'retrieve']:
            return [permissions.AllowAny()]
        return [permissions.IsAdminUser()]

class CategoryViewSet(viewsets.ModelViewSet):
    queryset = Category.objects.all()
    serializer_class = CategorySerializer

class ManufacturerViewSet(viewsets.ModelViewSet):
    queryset = Manufacturer.objects.all()
    serializer_class = ManufacturerSerializer

class CartViewSet(viewsets.ModelViewSet):
    queryset = Cart.objects.all()
    serializer_class = CartSerializer

class CartItemViewSet(viewsets.ModelViewSet):
    queryset = CartItem.objects.all()
    serializer_class = CartItemSerializer