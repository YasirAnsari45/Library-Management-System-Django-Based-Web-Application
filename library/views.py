from django.shortcuts import render, redirect
from django.db import transaction
from django.utils import timezone
from datetime import timedelta
from .models import Book, Author, Category, BookIssue, Reservation, Student, update_overdue_books
import openpyxl
from django.core.paginator import Paginator
from django.db.models import Q
from django.core.mail import send_mail
from django.conf import settings
from django.http import JsonResponse

MAX_ISSUES_PER_STUDENT = 3

ADMIN_USERNAME = getattr(settings, 'ADMIN_USERNAME', 'admin')
ADMIN_PASSWORD = getattr(settings, 'ADMIN_PASSWORD', 'library123')


def login_view(request):
    if request.session.get('is_logged_in'):
        return redirect('/')
    error = ""
    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
            request.session['is_logged_in'] = True
            request.session['admin_username'] = username
            return redirect('/')
        else:
            error = "Invalid username or password. Please try again."
    return render(request, "login.html", {"error": error})


def logout_view(request):
    request.session.flush()
    return redirect('/login/')


def login_required_redirect(view_func):
    def wrapper(request, *args, **kwargs):
        if not request.session.get('is_logged_in'):
            return redirect('/login/')
        return view_func(request, *args, **kwargs)
    wrapper.__name__ = view_func.__name__
    return wrapper


@login_required_redirect
def search_students_api(request):
    query = request.GET.get('q', '').strip()
    if len(query) < 2:
        return JsonResponse({'students': []})
    students = Student.objects.filter(
        Q(name__icontains=query) | Q(roll_no__icontains=query)
    ).values('id', 'name', 'roll_no', 'email', 'mobile')[:10]
    return JsonResponse({'students': list(students)})


def home(request):
    if not request.session.get('is_logged_in'):
        return redirect('/login/')
    return dashboard(request)


@login_required_redirect
def dashboard(request):
    today = timezone.now().date()

    total_books = Book.objects.count()
    issued_books = BookIssue.objects.filter(returned_at__isnull=True).count()
    issued_records = BookIssue.objects.count()
    overdue_books = BookIssue.objects.filter(
        returned_at__isnull=True,
        due_date__lt=today
    ).count()

    # ✅ FIX: Overdue (not returned) books ka bhi fine include karo
    total_fine = 0
    for issue in BookIssue.objects.all():
        if issue.returned_at:
            # Returned book - late return fine
            if issue.returned_at > issue.due_date:
                total_fine += (issue.returned_at - issue.due_date).days * 10
        else:
            # Still issued aur due_date nikal gayi
            if issue.due_date and today > issue.due_date:
                total_fine += (today - issue.due_date).days * 10

    total_students = Student.objects.count()
    reserved_books = Reservation.objects.filter(status='WAITING').count()
    notified_count = Reservation.objects.filter(status='NOTIFIED').count()

    return render(request, "home.html", {
        "total_books": total_books,
        "issued_books": issued_books,
        "issued_records": issued_records,
        "overdue_books": overdue_books,
        "reserved_books": reserved_books,
        "notified_count": notified_count,
        "total_fine": total_fine,
        "total_students": total_students,
    })


@login_required_redirect
def add_student(request):
    msg = ""
    if request.method == "POST":
        name = request.POST.get("name")
        roll = request.POST.get("roll")
        mobile = request.POST.get("mobile")
        email = request.POST.get("email")
        Student.objects.create(name=name, roll_no=roll, mobile=mobile, email=email)
        send_mail(
            subject="Library Registration Successful",
            message=(f"Hello {name},\n\nYou have been successfully registered.\n\nRegards,\nLibrary Team"),
            from_email=settings.EMAIL_HOST_USER,
            recipient_list=[email],
            fail_silently=True
        )
        msg = "Student registered successfully and email sent"
    return render(request, "add_student.html", {"msg": msg})


@login_required_redirect
def add_book(request):
    message = ""
    if request.method == "POST":
        title = request.POST.get("title")
        isbn = request.POST.get("isbn")
        author_name = request.POST.get("author")
        category_name = request.POST.get("category")
        total = int(request.POST.get("total"))
        author, _ = Author.objects.get_or_create(name=author_name)
        category, _ = Category.objects.get_or_create(name=category_name)
        Book.objects.create(
            title=title, isbn=isbn, author=author,
            category=category, total_copies=total, available_copies=total
        )
        message = "Book added successfully!"
    books = Book.objects.all()
    return render(request, "add_book.html", {"message": message, "books": books})


def notify_next_reserved_student(book):
    reservation = Reservation.objects.filter(
        book=book, status='WAITING'
    ).order_by("reserved_at").first()
    if reservation:
        reservation.status = 'NOTIFIED'
        reservation.notified_at = timezone.now()
        reservation.collection_deadline = timezone.now() + timedelta(hours=48)
        reservation.save()
        send_mail(
            subject="Your Reserved Book is Ready!",
            message=(
                f"Hello {reservation.student.name},\n\n"
                f"Book '{book.title}' is now available.\n"
                f"Collect by: {reservation.collection_deadline.strftime('%d %b %Y, %I:%M %p')}\n\n"
                f"Regards,\nLibrary Team"
            ),
            from_email=settings.EMAIL_HOST_USER,
            recipient_list=[reservation.student.email],
            fail_silently=True
        )
        return reservation
    return None


@login_required_redirect
def issue_book(request):
    books = Book.objects.filter(available_copies__gt=0, is_active=True)
    students = Student.objects.all()[:1000]
    notified_reservations = Reservation.objects.filter(
        status='NOTIFIED'
    ).select_related('student', 'book').order_by('collection_deadline')

    search = request.GET.get("q", "")
    issue_list = BookIssue.objects.select_related("book", "student").order_by("-issued_at")
    if search:
        issue_list = issue_list.filter(
            Q(student__name__icontains=search) |
            Q(student__roll_no__icontains=search) |
            Q(book__title__icontains=search)
        )
    paginator = Paginator(issue_list, 10)
    page_obj = paginator.get_page(request.GET.get("page"))

    base_ctx = {
        "books": books, "students": students,
        "page_obj": page_obj, "search": search,
        "notified_reservations": notified_reservations,
    }

    if request.method == "POST" and "issue_notified" in request.POST:
        reservation_id = request.POST.get("reservation_id")
        with transaction.atomic():
            reservation = Reservation.objects.select_for_update().get(id=reservation_id)
            if reservation.is_expired():
                reservation.status = 'EXPIRED'
                reservation.save()
                notify_next_reserved_student(reservation.book)
                return render(request, "issue_book.html", {**base_ctx, "error": "Reservation expired!"})
            student = reservation.student
            book = reservation.book
            if BookIssue.has_overdue(student):
                return render(request, "issue_book.html", {**base_ctx, "error": "Student has overdue books"})
            if BookIssue.active_count_for_student(student) >= MAX_ISSUES_PER_STUDENT:
                return render(request, "issue_book.html", {**base_ctx, "error": "Maximum issue limit reached"})
            issue = BookIssue.objects.create(student=student, book=book)
            book.available_copies -= 1
            book.save()
            reservation.status = 'FULFILLED'
            reservation.save()
        return redirect("/issue-book/")

    if request.method == "POST" and "cancel_notified" in request.POST:
        reservation_id = request.POST.get("reservation_id")
        with transaction.atomic():
            reservation = Reservation.objects.select_for_update().get(id=reservation_id)
            reservation.status = 'CANCELLED'
            reservation.save()
            notify_next_reserved_student(reservation.book)
        return redirect("/issue-book/")

    if request.method == "POST" and "issue_book" in request.POST:
        student_id = request.POST.get("student")
        book_id = request.POST.get("book")
        try:
            student = Student.objects.get(id=student_id)
        except Student.DoesNotExist:
            return render(request, "issue_book.html", {**base_ctx, "error": "Select a valid registered student"})
        if BookIssue.has_overdue(student):
            return render(request, "issue_book.html", {**base_ctx, "error": "Student has overdue books"})
        if BookIssue.active_count_for_student(student) >= MAX_ISSUES_PER_STUDENT:
            return render(request, "issue_book.html", {**base_ctx, "error": "Maximum issue limit reached"})
        with transaction.atomic():
            book = Book.objects.select_for_update().get(id=book_id)
            if book.available_copies <= 0:
                return render(request, "issue_book.html", {**base_ctx, "error": "Book not available"})
            issue = BookIssue.objects.create(student=student, book=book)
            book.available_copies -= 1
            book.save()
        send_mail(
            subject="Library Book Issued",
            message=(f"Hello {student.name},\n\nBook: {book.title}\nDue: {issue.due_date}\n\nRegards,\nLibrary Team"),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[student.email],
            fail_silently=True
        )
        return redirect("/issue-book/")

    if request.method == "POST" and "return_book" in request.POST:
        issue_id = request.POST.get("issue_id")
        current_page = request.POST.get("page", 1)
        with transaction.atomic():
            issue = BookIssue.objects.select_for_update().get(id=issue_id)
            issue.status = "RETURNED"
            issue.returned_at = timezone.now().date()
            issue.save()
            book = issue.book
            book.available_copies += 1
            book.save()
            notify_next_reserved_student(book)
        return redirect(f"/issue-book/?q={search}&page={current_page}")

    return render(request, "issue_book.html", base_ctx)


@login_required_redirect
def return_book(request):
    context = {}
    issues = BookIssue.objects.filter(status='ISSUED').select_related('student', 'book').order_by("-issued_at")
    if request.method == "POST":
        issue_id = request.POST.get("issue_id")
        with transaction.atomic():
            issue = BookIssue.objects.select_for_update().get(id=issue_id)
            issue.returned_at = timezone.now().date()
            issue.status = 'RETURNED'
            issue.save()
            book = issue.book
            book.available_copies += 1
            book.save()
            notify_next_reserved_student(book)
            context['fine'] = issue.fine_amount()
            context['success'] = "Book returned successfully."
    context['issues'] = issues
    return render(request, "return_book.html", context)


@login_required_redirect
def reserve_book(request):
    context = {}
    books = Book.objects.filter(is_active=True, available_copies=0)
    students = Student.objects.all()
    if request.method == "POST":
        student_id = request.POST.get("student")
        book_id = request.POST.get("book")
        try:
            student = Student.objects.get(id=student_id)
        except Student.DoesNotExist:
            context.update({'error': 'Student not registered', 'books': books, 'students': students})
            return render(request, "reserve_book.html", context)
        book = Book.objects.get(id=book_id)
        if book.available_copies > 0:
            context['error'] = "Book is available. No need to reserve."
        else:
            exists = Reservation.objects.filter(student=student, book=book, status__in=['WAITING', 'NOTIFIED']).exists()
            if exists:
                context['error'] = "Already reserved this book."
            else:
                Reservation.objects.create(student=student, book=book)
                context['success'] = "Book reserved successfully."
    context['books'] = books
    context['students'] = students
    return render(request, "reserve_book.html", context)


@login_required_redirect
def all_students(request):
    search = request.GET.get("q", "")
    students = Student.objects.all().order_by('name')
    if search:
        students = students.filter(
            Q(name__icontains=search) | Q(roll_no__icontains=search) |
            Q(email__icontains=search) | Q(mobile__icontains=search)
        )
    paginator = Paginator(students, 15)
    page_obj = paginator.get_page(request.GET.get("page"))
    return render(request, "all_students.html", {
        "page_obj": page_obj, "search": search,
        "total_students": Student.objects.count()
    })


@login_required_redirect
def reserved_books(request):
    status_filter = request.GET.get("status", "")
    search = request.GET.get("q", "")
    reservations = Reservation.objects.select_related("student", "book").all()
    if status_filter:
        reservations = reservations.filter(status=status_filter)
    if search:
        reservations = reservations.filter(
            Q(student__name__icontains=search) | Q(student__roll_no__icontains=search) | Q(book__title__icontains=search)
        )
    reservations = reservations.order_by("-reserved_at")
    paginator = Paginator(reservations, 15)
    page_obj = paginator.get_page(request.GET.get("page"))
    return render(request, "reserved_books.html", {
        "page_obj": page_obj, "search": search, "status_filter": status_filter,
        "waiting_count": Reservation.objects.filter(status='WAITING').count(),
        "notified_count": Reservation.objects.filter(status='NOTIFIED').count(),
        "fulfilled_count": Reservation.objects.filter(status='FULFILLED').count(),
        "cancelled_count": Reservation.objects.filter(status='CANCELLED').count(),
        "expired_count": Reservation.objects.filter(status='EXPIRED').count(),
    })


@login_required_redirect
def import_books_excel(request):
    if request.method == "POST":
        excel_file = request.FILES.get("excel_file")
        wb = openpyxl.load_workbook(excel_file)
        sheet = wb.active
        for row in sheet.iter_rows(min_row=2, values_only=True):
            isbn, title, author_name, category_name, total_copies = row
            author, _ = Author.objects.get_or_create(name=author_name)
            category, _ = Category.objects.get_or_create(name=category_name)
            Book.objects.get_or_create(
                isbn=isbn,
                defaults={"title": title, "author": author, "category": category,
                          "total_copies": total_copies, "available_copies": total_copies}
            )
        return redirect("/")
    return render(request, "import_books.html")


@login_required_redirect
def import_issues_excel(request):
    if request.method == "POST":
        file = request.FILES["excel"]
        wb = openpyxl.load_workbook(file)
        sheet = wb.active
        for row in sheet.iter_rows(min_row=2, values_only=True):
            student_name, book_name, author_name, category_name, issue_date, due_date, return_date, fine = row
            student, _ = Student.objects.get_or_create(
                name=student_name,
                defaults={'roll_no': f'AUTO-{student_name[:5]}', 'mobile': '0000000000',
                          'email': f'{student_name.replace(" ", "").lower()}@example.com'}
            )
            author, _ = Author.objects.get_or_create(name=author_name)
            category, _ = Category.objects.get_or_create(name=category_name)
            book, _ = Book.objects.get_or_create(
                title=book_name,
                defaults={"isbn": f"AUTO-{book_name[:5]}", "author": author, "category": category,
                          "total_copies": 1, "available_copies": 0}
            )
            BookIssue.objects.create(
                student=student, book=book, issued_at=issue_date, due_date=due_date,
                returned_at=return_date, status="RETURNED" if return_date else "ISSUED"
            )
        return redirect("/issue-book/")
    return render(request, "import_issues.html")


@login_required_redirect
def all_books(request):
    books = Book.objects.select_related("author", "category").all()
    return render(request, "all_books.html", {"books": books})


@login_required_redirect
def issued_records(request):
    records = BookIssue.objects.select_related("book", "student").order_by("-issued_at")
    paginator = Paginator(records, 10)
    page_obj = paginator.get_page(request.GET.get("page"))
    return render(request, "issued_records.html", {"page_obj": page_obj})


@login_required_redirect
def student_history(request):
    history = None
    student_name = ""
    error = ""
    if request.method == "GET" and "student" in request.GET:
        student_name = request.GET.get("student").strip()
        try:
            student = Student.objects.get(name=student_name)
        except Student.DoesNotExist:
            error = "Student not registered"
            return render(request, "student_history.html", {"error": error, "student_name": student_name})
        history = BookIssue.objects.select_related("book", "student").filter(
            student=student
        ).order_by("-issued_at")
    return render(request, "student_history.html", {
        "history": history, "student_name": student_name, "error": error
    })


@login_required_redirect
def overdue_books(request):
    today = timezone.now().date()
    overdue_list = BookIssue.objects.filter(
        returned_at__isnull=True,
        due_date__lt=today
    ).select_related("book", "student").order_by("-issued_at")

    # ✅ Student name + fine calculate karke pass karo
    overdue_with_fine = []
    for issue in overdue_list:
        days_overdue = (today - issue.due_date).days
        fine = days_overdue * 10
        overdue_with_fine.append({
            'issue': issue,
            'student_name': issue.student.name,
            'student_roll': issue.student.roll_no,
            'book_title': issue.book.title,
            'issued_at': issue.issued_at,
            'due_date': issue.due_date,
            'days_overdue': days_overdue,
            'fine': fine,
        })

    return render(request, "overdue_books.html", {
        "overdue_list": overdue_with_fine,
        "today": today,
    })


@login_required_redirect
def update_book(request, book_id):
    msg = ""
    error = ""
    try:
        book = Book.objects.get(id=book_id)
    except Book.DoesNotExist:
        return render(request, "update_book.html", {"error": "Book not found"})
    if request.method == "POST":
        try:
            new_copies = int(request.POST.get("new_copies", 0))
        except ValueError:
            error = "Invalid number entered"
        else:
            if new_copies <= 0:
                error = "Enter a positive number"
            else:
                book.total_copies += new_copies
                book.available_copies += new_copies
                book.save()
                msg = f"{new_copies} new copies added successfully"
    return render(request, "update_book.html", {"book": book, "msg": msg, "error": error, "issued_count": book.total_copies - book.available_copies,})