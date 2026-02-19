from django.db import models
from django.conf import settings
from django.utils import timezone
from datetime import timedelta


class Student(models.Model):
    name = models.CharField(max_length=100, unique=True)
    roll_no = models.CharField(max_length=20, unique=True)
    mobile = models.CharField(max_length=15)
    email = models.EmailField()

    def __str__(self):
        return self.name


class Category(models.Model):
    name = models.CharField(max_length=100)

    def __str__(self):
        return self.name


class Author(models.Model):
    name = models.CharField(max_length=100)

    def __str__(self):
        return self.name


class Book(models.Model):
    isbn = models.CharField(max_length=13, unique=True)
    title = models.CharField(max_length=200)
    author = models.ForeignKey(Author, on_delete=models.CASCADE)
    category = models.ForeignKey(Category, on_delete=models.CASCADE)
    total_copies = models.IntegerField()
    available_copies = models.IntegerField()
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.title
    

class BookIssue(models.Model):
    STATUS_CHOICES = (
        ('ISSUED', 'Issued'),
        ('RETURNED', 'Returned'),
        ('OVERDUE', 'Overdue'),
    )

    student = models.ForeignKey(Student, on_delete=models.PROTECT, related_name='book_issues')
    book = models.ForeignKey(Book, on_delete=models.PROTECT)
    issued_at = models.DateField(auto_now_add=True, null=True)
    due_date = models.DateField(null=True)
    returned_at = models.DateField(null=True, blank=True)
    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default='ISSUED'
    )

    class Meta:
        ordering = ['issued_at']

    def save(self, *args, **kwargs):
        if not self.pk:
            self.due_date = timezone.now().date() + timedelta(days=7)
            self.status = 'ISSUED'
        super().save(*args, **kwargs)

    def fine_amount(self):
        if self.returned_at and self.returned_at > self.due_date:
            return (self.returned_at - self.due_date).days * 10
        return 0

    def is_overdue(self):
        return self.status == 'ISSUED' and timezone.now().date() > self.due_date

    @staticmethod
    def active_count_for_student(student):
        """
        Count active issues for a student
        Args:
            student: Can be Student object or student ID
        """
        if isinstance(student, Student):
            student_id = student.id
        else:
            student_id = student
            
        return BookIssue.objects.filter(
            student_id=student_id,
            status='ISSUED'
        ).count()

    @staticmethod
    def has_overdue(student):
        """
        Check if student has overdue books
        Args:
            student: Can be Student object or student ID
        """
        if isinstance(student, Student):
            student_id = student.id
        else:
            student_id = student
            
        today = timezone.now().date()
        return BookIssue.objects.filter(
            student_id=student_id,
            status='ISSUED',
            due_date__lt=today
        ).exists()

    def __str__(self):
        return f"{self.student.name} | {self.book.title}"

    
class Reservation(models.Model):
    STATUS_CHOICES = (
        ('WAITING', 'Waiting'),          # Book abhi available nahi hai
        ('NOTIFIED', 'Notified'),        # Book ready, student ko email bhej diya
        ('FULFILLED', 'Fulfilled'),      # Student ne book collect kar liya
        ('CANCELLED', 'Cancelled'),      # Manually cancelled
        ('EXPIRED', 'Expired'),          # 48 hours ke andar collect nahi kiya
    )

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='reservations')
    book = models.ForeignKey(Book, on_delete=models.CASCADE)
    reserved_at = models.DateTimeField(default=timezone.now)
    notified_at = models.DateTimeField(null=True, blank=True)  # 🆕 Kab email bheja
    collection_deadline = models.DateTimeField(null=True, blank=True)  # 🆕 48 hours deadline
    status = models.CharField(
        max_length=10,
        choices=STATUS_CHOICES,
        default='WAITING'
    )

    class Meta:
        ordering = ['-reserved_at']  

    def __str__(self):
        return f"{self.student.name} | {self.book.title}"
    
    def is_expired(self):
        """Check if collection deadline has passed"""
        if self.status == 'NOTIFIED' and self.collection_deadline:
            return timezone.now() > self.collection_deadline
        return False
    
    def hours_remaining(self):
        """Calculate hours remaining to collect book"""
        if self.status == 'NOTIFIED' and self.collection_deadline:
            remaining = self.collection_deadline - timezone.now()
            hours = remaining.total_seconds() / 3600
            return max(0, round(hours, 1))
        return None


def update_overdue_books():
    """Update overdue book issues"""
    today = timezone.now().date()
    BookIssue.objects.filter(
        status='ISSUED',
        due_date__lt=today
    ).update(status='OVERDUE')


def expire_notified_reservations():
    """
    🆕 Expire reservations where student didn't collect book in 48 hours
    Run this as a background task (cron job / celery)
    """
    now = timezone.now()
    
    expired_reservations = Reservation.objects.filter(
        status='NOTIFIED',
        collection_deadline__lt=now
    )
    
    for reservation in expired_reservations:
        reservation.status = 'EXPIRED'
        reservation.save()
        
        # Notify next student in queue (if any)
        from .views import notify_next_reserved_student
        notify_next_reserved_student(reservation.book)