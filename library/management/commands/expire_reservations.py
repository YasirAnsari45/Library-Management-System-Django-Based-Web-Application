# File: management/commands/expire_reservations.py

from django.core.management.base import BaseCommand
from django.utils import timezone
from library.models import Reservation  # ✅ CORRECT


class Command(BaseCommand):
    help = 'Expire notified reservations that have passed 48-hour collection deadline'

    def handle(self, *args, **kwargs):
        now = timezone.now()
        
        expired_reservations = Reservation.objects.filter(
            status='NOTIFIED',
            collection_deadline__lt=now
        )
        
        count = expired_reservations.count()
        
        if count == 0:
            self.stdout.write(
                self.style.SUCCESS('No expired reservations found.')
            )
            return
        
        for reservation in expired_reservations:
            self.stdout.write(
                f'Expiring reservation: {reservation.student.name} - {reservation.book.title}'
            )
            
            reservation.status = 'EXPIRED'
            reservation.save()
            
            from library.views import notify_next_reserved_student  # ✅ CORRECT
            next_reservation = notify_next_reserved_student(reservation.book)
            
            if next_reservation:
                self.stdout.write(
                    self.style.SUCCESS(
                        f'  → Notified next student: {next_reservation.student.name}'
                    )
                )
        
        self.stdout.write(
            self.style.SUCCESS(f'Successfully expired {count} reservation(s)')
        )