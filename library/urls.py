from django.contrib import admin
from django.urls import path
from library import views  # ← apna app name yahan use karo

urlpatterns = [
    path('admin/', admin.site.urls),

    # ===================== AUTH =====================
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),

    # ===================== DASHBOARD =====================
    path('', views.dashboard, name='dashboard'),

    # ===================== OPERATIONS =====================
    path('issue-book/', views.issue_book, name='issue_book'),
    path('reserve-book/', views.reserve_book, name='reserve_book'),

    # ===================== MANAGEMENT =====================
    path('books/', views.all_books, name='all_books'),
    path('all-students/', views.all_students, name='all_students'),
    path('overdue-books/', views.overdue_books, name='overdue_books'),
    path('issued-records/', views.issued_records, name='issued_records'),
    path('reserved-books/', views.reserved_books, name='reserved_books'),

    # ===================== ADD NEW =====================
    path('add-student/', views.add_student, name='add_student'),
    path('add-book/', views.add_book, name='add_book'),

    # ===================== TOOLS =====================
    path('student-history/', views.student_history, name='student_history'),
    path('import-books/', views.import_books_excel, name='import_books'),
    path('return-book/', views.return_book, name='return_book'),
    path('update-book/<int:book_id>/', views.update_book, name='update_book'),

    # ===================== API =====================
    path('api/search-students/', views.search_students_api, name='search_students_api'),
]