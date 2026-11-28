from django.db import migrations


CATEGORIES = [
    ("Software & Development", "software-development", "Code, applications, plugins, and developer tools."),
    ("Design & Creative", "design-creative", "Templates, graphics, illustrations, and creative assets."),
    ("Education & Learning", "education-learning", "Courses, guides, study materials, and learning resources."),
    ("Business & Productivity", "business-productivity", "Business resources, workflows, and productivity tools."),
    ("Media & Content", "media-content", "Digital media, audio, video, and content services."),
]


def create_categories(apps, schema_editor):
    Category = apps.get_model("api", "Category")
    for name, slug, description in CATEGORIES:
        Category.objects.get_or_create(
            slug=slug,
            defaults={"name": name, "description": description, "is_active": True},
        )


def remove_categories(apps, schema_editor):
    Category = apps.get_model("api", "Category")
    Category.objects.filter(slug__in=[item[1] for item in CATEGORIES]).delete()


class Migration(migrations.Migration):
    dependencies = [("api", "0001_initial")]
    operations = [migrations.RunPython(create_categories, remove_categories)]
