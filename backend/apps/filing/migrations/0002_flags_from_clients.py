"""The eligibility answers move from the client to the return: an answer confirmed in or after the assessment year goes with
the return of that year. An older one is left behind, as the software asked for it again anyway. Returns already filed
get the first line of their status history."""
import datetime as dt

from django.db import migrations

FLAGS = {"is_director_in_company": "director", "holds_unlisted_equity_shares": "unlisted_shares", "has_foreign_income_or_assets": "foreign_assets"}


def copy(apps, schema_editor):
    Computation, ItrInfo = apps.get_model("computation", "Computation"), apps.get_model("filing", "ItrInfo")
    PostFiling, FilingStatus = apps.get_model("filing", "PostFiling"), apps.get_model("filing", "FilingStatus")
    for comp in Computation.objects.select_related("client"):
        begins = dt.date(int(comp.ay[:4]), 4, 1)
        answers = {key: getattr(comp.client, flag) for flag, key in FLAGS.items()
                   if getattr(comp.client, flag) is not None and (on := getattr(comp.client, f"{flag}_confirmed_on")) is not None and on >= begins}
        if answers:
            ItrInfo.objects.get_or_create(computation=comp, defaults={"answers": answers})
        if comp.status == "filed" and comp.filed_on:
            gone = comp.filing_section == "DISCARDED"
            PostFiling.objects.get_or_create(computation=comp, defaults={"closed": gone, "by_itself": gone, "route": "none" if gone else "", "reason": "The return was discarded." if gone else ""})
            FilingStatus.objects.get_or_create(computation=comp, state="discarded" if gone else "filed", on=comp.filed_on, defaults={"source": "system"})


class Migration(migrations.Migration):

    dependencies = [
        ("filing", "0001_initial"),
        ("core", "0003_assessee_statuses"),
    ]

    operations = [migrations.RunPython(copy, migrations.RunPython.noop)]
