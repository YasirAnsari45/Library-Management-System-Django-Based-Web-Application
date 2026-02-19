from django.urls import path
from . import views
from .views import import_books_excel
urlpatterns = [
    # path('', views.login_view, name='login'),
    path('', views.home, name='home'),
    # path('logout/', views.logout_view, name='logout'),
    path('add-book/', views.add_book),
    path('issue-book/', views.issue_book),
    path('return-book/', views.return_book),
    path("import-books/", views.import_books_excel, name="import_books"),
    path("import-issues/", views.import_issues_excel, name="import_issues"),
    path("books/", views.all_books, name="all_books"),
    path("issued-records/", views.issued_records, name="issued_records"),
    path("reserve-book/", views.reserve_book, name="reserve_book"),
    path('add-student/', views.add_student),
    path('student-history/', views.student_history),
    path("overdue-books/", views.overdue_books),
    path("update-book/<int:book_id>/", views.update_book, name="update_book"),
    path('all-students/', views.all_students, name='all_students'),
    path('reserved-books/', views.reserved_books, name='reserved_books'),
     path('api/search-students/', views.search_students_api, name='search_students_api'),
]
