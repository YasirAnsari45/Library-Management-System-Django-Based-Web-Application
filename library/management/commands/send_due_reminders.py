from django.core.management.base import BaseCommand
from django.utils import timezone
from django.core.mail import send_mail
from django.conf import settings
from datetime import timedelta

from library.models import BookIssue, Student


class Command(BaseCommand):
    help = "Send due date reminder emails (1 day before)"

    def handle(self, *args, **kwargs):
        tomorrow = timezone.now().date() + timedelta(days=1)

        issues = BookIssue.objects.filter(
            returned_at__isnull=True,
            due_date=tomorrow
        )

        for issue in issues:
            try:
                student = Student.objects.get(name=issue.student_name)
            except Student.DoesNotExist:
                continue

            send_mail(
                subject="Library Reminder: Book Due Tomorrow",
                message=(
                    f"Hello {student.name},\n\n"
                    f"This is a reminder that the book '{issue.book.title}' "
                    f"is due tomorrow ({issue.due_date}).\n\n"
                    "Please return the book on time to avoid a fine.\n\n"
                    "Regards,\nLibrary Team"
                ),
                from_email=settings.EMAIL_HOST_USER,
                recipient_list=[student.email],
                fail_silently=True
            )

        self.stdout.write(
            self.style.SUCCESS("Due date reminder emails sent successfully")
        )
