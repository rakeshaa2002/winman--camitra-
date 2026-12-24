from cryptography.fernet import Fernet
from django.conf import settings
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Writes the key that locks saved portal passwords into backend/.env, once. The key itself is never shown."

    def handle(self, *args, **options):
        path = settings.BASE_DIR / ".env"
        text = path.read_text(encoding="utf-8-sig") if path.exists() else ""
        if any(ln.strip().startswith("CAMITRA_CREDENTIAL_KEY=") and ln.strip() != "CAMITRA_CREDENTIAL_KEY=" for ln in text.splitlines()):
            self.stdout.write("There is a key already; it was not changed.")
            return
        with path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(("" if not text or text.endswith("\n") else "\n") + f"CAMITRA_CREDENTIAL_KEY={Fernet.generate_key().decode()}\n")
        self.stdout.write(f"Key written to {path}. Keep a copy of that file apart from the database backups: without it the saved passwords have to be typed again.")
