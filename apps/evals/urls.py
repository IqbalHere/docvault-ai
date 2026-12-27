from django.urls import path
from . import views

urlpatterns = [
    path('evals/', views.eval_dashboard, name='eval_dashboard'),
    path('evals/feedback/<uuid:log_id>/', views.submit_feedback, name='submit_feedback'),
]
