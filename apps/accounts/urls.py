from django.urls import path
from . import views

urlpatterns = [
    path('', views.landing_page, name='landing_page'),
    path('demo/login/<str:persona>/', views.demo_login, name='demo_login'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
]
