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
from django.http import JsonResponse  # 🆕 For AJAX responses

MAX_ISSUES_PER_STUDENT = 3


# 🆕 AJAX ENDPOINT - Search Students
def search_students_api(request):
    """
    API endpoint for autocomplete student search
    GET /api/search-students/?q=john
    """
    query = request.GET.get('q', '').strip()
    
    if len(query) < 2:
        return JsonResponse({'students': []})
    
    students = Student.objects.filter(
        Q(name__icontains=query) | Q(roll_no__icontains=query)
    ).values('id', 'name', 'roll_no', 'email', 'mobile')[:10]
    
    return JsonResponse({'students': list(students)})


def home(request):
    return render(request, "home.html")


def add_student(request):
    msg = ""

    if request.method == "POST":
        name = request.POST.get("name")
        roll = request.POST.get("roll")
        mobile = request.POST.get("mobile")
        email = request.POST.get("email")

        Student.objects.create(
            name=name,
            roll_no=roll,
            mobile=mobile,
            email=email
        )

        # 📧 WELCOME EMAIL
        send_mail(
            subject="Library Registration Successful",
            message=(
                f"Hello {name},\n\n"
                "You have been successfully registered in the Library Management System.\n"
                "You can now issue books from the library.\n\n"
                "Regards,\nLibrary Team"
            ),
            from_email=settings.EMAIL_HOST_USER,
            recipient_list=[email],
            fail_silently=True
        )

        msg = "Student registered successfully and email sent"

    return render(request, "add_student.html", {"msg": msg})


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
            title=title,
            isbn=isbn,
            author=author,
            category=category,
            total_copies=total,
            available_copies=total
        )

        message = "Book added successfully!"

    books = Book.objects.all()

    return render(request, "add_book.html", {
        "message": message,
        "books": books
    })


def notify_next_reserved_student(book):
    """
    🆕 Notify next student in reservation queue when book becomes available
    """
    reservation = Reservation.objects.filter(
        book=book,
        status='WAITING'
    ).order_by("reserved_at").first()
    
    if reservation:
        # Update reservation status
        reservation.status = 'NOTIFIED'
        reservation.notified_at = timezone.now()
        reservation.collection_deadline = timezone.now() + timedelta(hours=48)
        reservation.save()
        
        # Send email notification
        send_mail(
            subject="📚 Your Reserved Book is Ready for Collection!",
            message=(
                f"Hello {reservation.student.name},\n\n"
                f"Good news! The book you reserved is now available:\n\n"
                f"Book Title: {book.title}\n"
                f"Available From: {timezone.now().strftime('%d %b %Y, %I:%M %p')}\n"
                f"Collection Deadline: {reservation.collection_deadline.strftime('%d %b %Y, %I:%M %p')}\n\n"
                f"⏰ IMPORTANT: Please collect this book within 48 hours.\n"
                f"If you don't collect it within this time, your reservation will be cancelled "
                f"and the book will be available to others.\n\n"
                f"Please visit the library to collect your book.\n\n"
                f"Regards,\nLibrary Team"
            ),
            from_email=settings.EMAIL_HOST_USER,
            recipient_list=[reservation.student.email],
            fail_silently=True
        )
        
        return reservation
    
    return None


def issue_book(request):
    # 📚 Books available for issuing
    books = Book.objects.filter(available_copies__gt=0, is_active=True)

    # 👤 All registered students (for autocomplete - limit to 1000 for performance)
    students = Student.objects.all()[:1000]

    # 🔔 Get notified reservations (students who need to collect books)
    notified_reservations = Reservation.objects.filter(
        status='NOTIFIED'
    ).select_related('student', 'book').order_by('collection_deadline')

    # 🔍 SEARCH
    search = request.GET.get("q", "")
    issue_list = BookIssue.objects.select_related("book", "student").order_by("-issued_at")

    if search:
        issue_list = issue_list.filter(
            Q(student__name__icontains=search) |
            Q(student__roll_no__icontains=search) |
            Q(book__title__icontains=search)
        )

    # 📄 PAGINATION
    paginator = Paginator(issue_list, 10)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    # ===================== ISSUE BOOK TO NOTIFIED STUDENT =====================
    if request.method == "POST" and "issue_notified" in request.POST:
        reservation_id = request.POST.get("reservation_id")
        
        with transaction.atomic():
            reservation = Reservation.objects.select_for_update().get(id=reservation_id)
            
            # Check if expired
            if reservation.is_expired():
                reservation.status = 'EXPIRED'
                reservation.save()
                
                # Notify next student
                notify_next_reserved_student(reservation.book)
                
                return render(request, "issue_book.html", {
                    "books": books,
                    "students": students,
                    "page_obj": page_obj,
                    "search": search,
                    "notified_reservations": notified_reservations,
                    "error": "Reservation expired! Next student has been notified."
                })
            
            student = reservation.student
            book = reservation.book
            
            # Check student eligibility
            if BookIssue.has_overdue(student):
                return render(request, "issue_book.html", {
                    "books": books,
                    "students": students,
                    "page_obj": page_obj,
                    "search": search,
                    "notified_reservations": notified_reservations,
                    "error": "Student has overdue books"
                })
            
            if BookIssue.active_count_for_student(student) >= MAX_ISSUES_PER_STUDENT:
                return render(request, "issue_book.html", {
                    "books": books,
                    "students": students,
                    "page_obj": page_obj,
                    "search": search,
                    "notified_reservations": notified_reservations,
                    "error": "Maximum issue limit reached"
                })
            
            # Issue the book
            issue = BookIssue.objects.create(
                student=student,
                book=book
            )
            
            book.available_copies -= 1
            book.save()
            
            # Update reservation
            reservation.status = 'FULFILLED'
            reservation.save()
            
            # Send confirmation email
            send_mail(
                subject="Library Book Issued – Due Date",
                message=(
                    f"Hello {student.name},\n\n"
                    f"You have successfully collected your reserved book:\n\n"
                    f"Book Title: {book.title}\n"
                    f"Issue Date: {issue.issued_at}\n"
                    f"Due Date: {issue.due_date}\n\n"
                    "Please return the book on time to avoid fine.\n\n"
                    "Regards,\nLibrary Team"
                ),
                from_email=settings.EMAIL_HOST_USER,
                recipient_list=[student.email],
                fail_silently=True
            )
        
        return redirect("/issue-book/")

    # ===================== CANCEL NOTIFIED RESERVATION =====================
    if request.method == "POST" and "cancel_notified" in request.POST:
        reservation_id = request.POST.get("reservation_id")
        
        with transaction.atomic():
            reservation = Reservation.objects.select_for_update().get(id=reservation_id)
            reservation.status = 'CANCELLED'
            reservation.save()
            
            # Notify next student in queue
            notify_next_reserved_student(reservation.book)
        
        return redirect("/issue-book/")

    # ===================== NORMAL ISSUE BOOK =====================
    if request.method == "POST" and "issue_book" in request.POST:
        student_id = request.POST.get("student")
        book_id = request.POST.get("book")

        try:
            student = Student.objects.get(id=student_id)
        except Student.DoesNotExist:
            return render(request, "issue_book.html", {
                "books": books,
                "students": students,
                "page_obj": page_obj,
                "search": search,
                "notified_reservations": notified_reservations,
                "error": "Select a valid registered student"
            })

        if BookIssue.has_overdue(student):
            return render(request, "issue_book.html", {
                "books": books,
                "students": students,
                "page_obj": page_obj,
                "search": search,
                "notified_reservations": notified_reservations,
                "error": "Student has overdue books"
            })

        if BookIssue.active_count_for_student(student) >= MAX_ISSUES_PER_STUDENT:
            return render(request, "issue_book.html", {
                "books": books,
                "students": students,
                "page_obj": page_obj,
                "search": search,
                "notified_reservations": notified_reservations,
                "error": "Maximum issue limit reached"
            })

        with transaction.atomic():
            book = Book.objects.select_for_update().get(id=book_id)

            if book.available_copies <= 0:
                return render(request, "issue_book.html", {
                    "books": books,
                    "students": students,
                    "page_obj": page_obj,
                    "search": search,
                    "notified_reservations": notified_reservations,
                    "error": "Book not available"
                })

            issue = BookIssue.objects.create(
                student=student,
                book=book
            )

            book.available_copies -= 1
            book.save()

        # 📧 EMAIL – ISSUE CONFIRMATION
        send_mail(
            subject="Library Book Issued – Due Date",
            message=(
                f"Hello {student.name},\n\n"
                f"You have issued the book: {book.title}\n"
                f"Issue Date: {issue.issued_at}\n"
                f"Due Date: {issue.due_date}\n\n"
                "Please return the book on time to avoid fine.\n\n"
                "Regards,\nLibrary Team"
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[student.email],
            fail_silently=True
        )

        return redirect("/issue-book/")

    # ===================== RETURN BOOK =====================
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

            # 🔔 NOTIFY RESERVED STUDENT (48 HOURS WAITING PERIOD)
            notify_next_reserved_student(book)

        return redirect(f"/issue-book/?q={search}&page={current_page}")

    # ===================== PAGE LOAD =====================
    return render(request, "issue_book.html", {
        "books": books,
        "students": students,
        "page_obj": page_obj,
        "search": search,
        "notified_reservations": notified_reservations
    })


def return_book(request):
    context = {}
    # ✅ ADDED: .order_by("-issued_at") - Recent records first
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

            # 🔔 Notify reserved student
            notify_next_reserved_student(book)

            context['fine'] = issue.fine_amount()
            context['success'] = "Book returned successfully. Reserved student has been notified."

    context['issues'] = issues
    return render(request, "return_book.html", context)


def dashboard(request):
    today = timezone.now().date()

    total_books = Book.objects.count()
    issued_books = BookIssue.objects.filter(returned_at__isnull=True).count()
    issued_records = BookIssue.objects.count()
    overdue_books = BookIssue.objects.filter(
        returned_at__isnull=True,
        due_date__lt=today
    ).count()

    total_fine = 0
    for issue in BookIssue.objects.all():
        total_fine += issue.fine_amount()

    total_students = Student.objects.count()
    reserved_books = Reservation.objects.filter(status='WAITING').count()
    
    # 🆕 Notified reservations count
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
            context['error'] = "Student not registered"
            context['books'] = books
            context['students'] = students
            return render(request, "reserve_book.html", context)

        book = Book.objects.get(id=book_id)

        if book.available_copies > 0:
            context['error'] = "Book is available. No need to reserve."
        else:
            exists = Reservation.objects.filter(
                student=student,
                book=book,
                status__in=['WAITING', 'NOTIFIED']
            ).exists()

            if exists:
                context['error'] = "You already reserved this book."
            else:
                Reservation.objects.create(
                    student=student,
                    book=book
                )
                context['success'] = "Book reserved successfully."

    context['books'] = books
    context['students'] = students
    return render(request, "reserve_book.html", context)


def all_students(request):
    search = request.GET.get("q", "")
    students = Student.objects.all().order_by('name')
    
    if search:
        students = students.filter(
            Q(name__icontains=search) |
            Q(roll_no__icontains=search) |
            Q(email__icontains=search) |
            Q(mobile__icontains=search)
        )
    
    paginator = Paginator(students, 15)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)
    
    return render(request, "all_students.html", {
        "page_obj": page_obj,
        "search": search,
        "total_students": Student.objects.count()
    })


def reserved_books(request):
    status_filter = request.GET.get("status", "")
    search = request.GET.get("q", "")
    
    reservations = Reservation.objects.select_related("student", "book").all()
    
    if status_filter:
        reservations = reservations.filter(status=status_filter)
    
    if search:
        reservations = reservations.filter(
            Q(student__name__icontains=search) |
            Q(student__roll_no__icontains=search) |
            Q(book__title__icontains=search)
        )
    
    reservations = reservations.order_by("-reserved_at")
    
    paginator = Paginator(reservations, 15)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)
    
    # Stats
    waiting_count = Reservation.objects.filter(status='WAITING').count()
    notified_count = Reservation.objects.filter(status='NOTIFIED').count()
    fulfilled_count = Reservation.objects.filter(status='FULFILLED').count()
    cancelled_count = Reservation.objects.filter(status='CANCELLED').count()
    expired_count = Reservation.objects.filter(status='EXPIRED').count()
    
    return render(request, "reserved_books.html", {
        "page_obj": page_obj,
        "search": search,
        "status_filter": status_filter,
        "waiting_count": waiting_count,
        "notified_count": notified_count,
        "fulfilled_count": fulfilled_count,
        "cancelled_count": cancelled_count,
        "expired_count": expired_count,
    })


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
                defaults={
                    "title": title,
                    "author": author,
                    "category": category,
                    "total_copies": total_copies,
                    "available_copies": total_copies,
                }
            )

        return redirect("/")

    return render(request, "import_books.html")


def import_issues_excel(request):
    if request.method == "POST":
        file = request.FILES["excel"]

        wb = openpyxl.load_workbook(file)
        sheet = wb.active

        for row in sheet.iter_rows(min_row=2, values_only=True):
            (
                student_name,
                book_name,
                author_name,
                category_name,
                issue_date,
                due_date,
                return_date,
                fine
            ) = row

            student, _ = Student.objects.get_or_create(
                name=student_name,
                defaults={
                    'roll_no': f'AUTO-{student_name[:5]}',
                    'mobile': '0000000000',
                    'email': f'{student_name.replace(" ", "").lower()}@example.com'
                }
            )

            author, _ = Author.objects.get_or_create(name=author_name)
            category, _ = Category.objects.get_or_create(name=category_name)

            book, _ = Book.objects.get_or_create(
                title=book_name,
                defaults={
                    "isbn": f"AUTO-{book_name[:5]}",
                    "author": author,
                    "category": category,
                    "total_copies": 1,
                    "available_copies": 0,
                }
            )

            issue = BookIssue.objects.create(
                student=student,
                book=book,
                issued_at=issue_date,
                due_date=due_date,
                returned_at=return_date,
                status="RETURNED" if return_date else "ISSUED"
            )

        return redirect("/issue-book/")

    return render(request, "import_issues.html")


def all_books(request):
    books = Book.objects.select_related("author", "category").all()
    return render(request, "all_books.html", {
        "books": books
    })


def issued_records(request):
    records = BookIssue.objects.select_related("book", "student").order_by("-issued_at")

    paginator = Paginator(records, 10)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    return render(request, "issued_records.html", {
        "page_obj": page_obj
    })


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
            return render(request, "student_history.html", {
                "error": error,
                "student_name": student_name
            })

        history = BookIssue.objects.select_related("book", "student").filter(
            student=student
        ).order_by("-issued_at")

    return render(request, "student_history.html", {
        "history": history,
        "student_name": student_name,
        "error": error
    })


def overdue_books(request):
    today = timezone.now().date()

    # ✅ ADDED: .order_by("-issued_at") - Recent records first
    overdue_list = BookIssue.objects.filter(
        returned_at__isnull=True,
        due_date__lt=today
    ).select_related("book", "student").order_by("-issued_at")

    return render(request, "overdue_books.html", {
        "overdue_list": overdue_list
    })


def update_book(request, book_id):
    msg = ""
    error = ""

    try:
        book = Book.objects.get(id=book_id)
    except Book.DoesNotExist:
        return render(request, "update_book.html", {
            "error": "Book not found or may have been deleted"
        })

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

    return render(request, "update_book.html", {
        "book": book,
        "msg": msg,
        "error": error
    })