from django.urls import path
from . import views
from accounts import views as accounts_views

urlpatterns = [
    path('', views.home, name='home'),
    path('make-trip/', views.make_trip, name='make_trip'),
    path('trip-history/', views.trip_history, name='trip_history'),
    path('trip-list/', views.trip_list, name='trip_list'),
    # Delegates to the single authoritative login in accounts/views.py
    path('login/', accounts_views.login_view, name='login'),
    path('trip/<int:trip_id>/view-expenses/', views.view_expenses, name='view_expenses'),
    path('trip/<int:trip_id>/add-expense/', views.add_expense, name='add_expense'),
    path('trip/<int:trip_id>/edit/', views.edit_trip, name='edit_trip'),
    path('trip/<int:trip_id>/access/', views.manage_access, name='manage_access'),
    path('trip/<int:trip_id>/budgets/', views.trip_budgets, name='trip_budgets'),
    path('trip/<int:trip_id>/my-balance/', views.my_balance, name='my_balance'),
    path('trip/<int:trip_id>/my-balance/link/', views.link_me, name='link_me'),
    path('join/<str:token>/', views.join_trip, name='join_trip'),
    path('trip/<int:trip_id>/dashboard/', views.trip_dashboard, name='trip_dashboard'),
    path('trip/<int:trip_id>/cover/', views.trip_cover, name='trip_cover'),
    path('trip/<int:trip_id>/photos/', views.trip_photos_videos, name='trip_photos_videos'),
    path('trip/<int:trip_id>/memory-links/', views.memory_links_save, name='memory_links_save'),

    # ✅ NEW — OCR endpoint
    path('trip/<int:trip_id>/ocr-receipt/', views.ocr_receipt, name='ocr_receipt'),
    path('expense/<int:expense_id>/toggle-favorite/', views.toggle_favorite, name='toggle_favorite'),
    path('trip/<int:trip_id>/split-bill/', views.split_bill, name='split_bill'),
    path('trip/<int:trip_id>/settlement/', views.settlement, name='settlement'),
    path('trip/<int:trip_id>/settlement/mark-paid/', views.mark_settlement_paid, name='mark_settlement_paid'),
    path('trip/<int:trip_id>/settlement/unmark-paid/<int:payment_id>/', views.unmark_settlement_paid, name='unmark_settlement_paid'),
    path('trip/<int:trip_id>/settlement/claim-paid/', views.settlement_claim_paid, name='settlement_claim_paid'),
    path('trip/<int:trip_id>/settlement/pending/<int:payment_id>/', views.settlement_pending_action, name='settlement_pending_action'),
    path('trip/<int:trip_id>/settlement/qr/', views.settlement_qr, name='settlement_qr'),
    path('trip/<int:trip_id>/upi-id/', views.set_upi_id, name='set_upi_id'),
    path('trip/<int:trip_id>/export-pdf/', views.export_expenses_pdf, name='export_expenses_pdf'),
    # ✅ NEW — Spending Heatmap Analytics
    path('trip/<int:trip_id>/analytics/', views.spending_heatmap, name='spending_heatmap'),
    path('trip/<int:trip_id>/heatmap-ajax/', views.heatmap_ajax, name='heatmap_ajax'),
    path('trip/<int:trip_id>/activity/', views.activity_feed, name='activity_feed'),
    path('loading/', views.loading_view, name='loading'),
    path('offline/', views.offline_view, name='offline'),
    path('trip/<int:trip_id>/checklist/', views.trip_checklist, name='trip_checklist'),
    path('trip/<int:trip_id>/checklist/state/', views.checklist_state, name='checklist_state'),
    path('trip/<int:trip_id>/checklist/items/add/', views.checklist_item_add, name='checklist_item_add'),
    path('trip/<int:trip_id>/checklist/items/<int:item_id>/edit/', views.checklist_item_edit, name='checklist_item_edit'),
    path('trip/<int:trip_id>/checklist/items/<int:item_id>/delete/', views.checklist_item_delete, name='checklist_item_delete'),
    path('trip/<int:trip_id>/checklist/items/<int:item_id>/confirm/', views.checklist_item_confirm, name='checklist_item_confirm'),
    path('checklist/nav/', views.checklist_nav, name='checklist_nav'),
    path('trip/<int:trip_id>/sync-offline-expense/', views.sync_offline_expense, name='sync_offline_expense'),
    # Offline-first: connectivity/auth/CSRF probe + idempotent batch sync
    path('offline-sync/ping/', views.offline_sync_ping, name='offline_sync_ping'),
    path('offline-sync/expenses/', views.sync_offline_expenses, name='sync_offline_expenses'),

    # Feature 12: Location Map
    path('trip/<int:trip_id>/expense-map/', views.expense_map, name='expense_map'),

    # Feature 13: Weather History
    path('trip/<int:trip_id>/weather-history/', views.weather_history, name='weather_history'),
]