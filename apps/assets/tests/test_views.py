from unittest import mock

import segno
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.assets.models import Asset


def form_values(**overrides):
    values = {
        "asset_code": "Pump-A",
        "name": "Cooling pump",
        "model": "CP-100",
        "location": "Room 1",
        "commissioning_year": "2024",
        "owner_name": "Li Wei",
        "production_line": "Line A",
        "process": "Cooling",
        "manufacturer": "Factory Works",
    }
    values.update(overrides)
    return values


class AssetFormAndViewTests(TestCase):
    def test_optional_qr_dependency_is_not_loaded_with_the_register_app(self):
        from apps.assets import views

        self.assertNotIn("segno", views.__dict__)

    def test_create_asset_requires_all_required_fields(self):
        response = self.client.post(reverse("assets:create"), {})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            set(response.context["form"].errors),
            {
                "asset_code",
                "name",
                "model",
                "location",
                "commissioning_year",
                "owner_name",
            },
        )

    def test_create_and_edit_asset_preserve_uuid(self):
        response = self.client.post(reverse("assets:create"), form_values())

        self.assertEqual(response.status_code, 302)
        asset = Asset.objects.get(asset_code="Pump-A")
        asset_id = asset.pk

        response = self.client.post(
            reverse("assets:update", kwargs={"asset_id": asset_id}),
            form_values(asset_code="Pump-B", name="Updated pump"),
        )

        self.assertEqual(response.status_code, 302)
        asset.refresh_from_db()
        self.assertEqual(asset.pk, asset_id)
        self.assertEqual(asset.asset_code, "Pump-B")
        self.assertEqual(asset.name, "Updated pump")

    def test_duplicate_code_is_case_insensitive_and_edit_excludes_self(self):
        asset = Asset.objects.create(
            asset_code="Pump-A",
            name="Cooling pump",
            model="CP-100",
            location="Room 1",
            commissioning_year=2024,
            owner_name="Li Wei",
        )

        create_response = self.client.post(
            reverse("assets:create"), form_values(asset_code=" pump-a ")
        )
        self.assertEqual(create_response.status_code, 200)
        self.assertIn("asset_code", create_response.context["form"].errors)

        edit_response = self.client.post(
            reverse("assets:update", kwargs={"asset_id": asset.pk}),
            form_values(asset_code=" Pump-A "),
        )
        self.assertEqual(edit_response.status_code, 302)

    def test_create_reports_code_collision_when_database_rejects_racing_save(self):
        with mock.patch.object(Asset, "save", side_effect=IntegrityError("unique collision")):
            response = self.client.post(reverse("assets:create"), form_values())

        self.assertEqual(response.status_code, 200)
        self.assertIn("asset_code", response.context["form"].errors)

    def test_update_reports_code_collision_when_database_rejects_racing_save(self):
        asset = Asset.objects.create(
            asset_code="P-101",
            name="Water pump",
            model="A1",
            location="North",
            commissioning_year=2024,
            owner_name="Owner A",
        )

        with mock.patch.object(Asset, "save", side_effect=IntegrityError("unique collision")):
            response = self.client.post(
                reverse("assets:update", kwargs={"asset_id": asset.pk}),
                form_values(asset_code="P-102"),
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("asset_code", response.context["form"].errors)

    def test_edit_form_reports_legacy_parent_cycle_as_non_field_error(self):
        first = Asset.objects.create(
            asset_code="Cycle-A",
            name="Pump A",
            model="A1",
            location="North",
            commissioning_year=2024,
            owner_name="Owner A",
        )
        second = Asset.objects.create(
            asset_code="Cycle-B",
            name="Pump B",
            model="B1",
            location="South",
            commissioning_year=2024,
            owner_name="Owner B",
        )
        Asset.objects.filter(pk=first.pk).update(parent_id=second.pk)
        Asset.objects.filter(pk=second.pk).update(parent_id=first.pk)

        response = self.client.post(
            reverse("assets:update", kwargs={"asset_id": first.pk}),
            form_values(asset_code="Cycle-A", name="Updated pump"),
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("__all__", response.context["form"].errors)
        message = str(response.context["form"].non_field_errors())
        self.assertIn("Cycle-A", message)
        self.assertIn("Cycle-B", message)

    def test_asset_search_matches_code_name_and_location(self):
        code_match = Asset.objects.create(
            asset_code="P-101",
            name="Water pump",
            model="A1",
            location="North",
            commissioning_year=2024,
            owner_name="Owner A",
        )
        name_match = Asset.objects.create(
            asset_code="F-202",
            name="Cooling Fan",
            model="B2",
            location="South",
            commissioning_year=2023,
            owner_name="Owner B",
        )
        location_match = Asset.objects.create(
            asset_code="M-303",
            name="Conveyor",
            model="C3",
            location="West Bay",
            commissioning_year=2022,
            owner_name="Owner C",
        )

        for query, expected_asset in (
            ("p-101", code_match),
            ("COOLING", name_match),
            ("west bay", location_match),
        ):
            with self.subTest(query=query):
                response = self.client.get(reverse("assets:list"), {"q": query})
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, expected_asset.asset_code)
                self.assertEqual(list(response.context["assets"]), [expected_asset])

    def test_detail_and_qr_routes_use_same_asset(self):
        asset = Asset.objects.create(
            asset_code="P-101",
            name="Water pump",
            model="A1",
            location="North",
            commissioning_year=2024,
            owner_name="Owner A",
        )

        detail_path = reverse("assets:detail", kwargs={"asset_id": asset.pk})
        detail_response = self.client.get(detail_path)
        self.assertEqual(detail_response.status_code, 200)
        self.assertEqual(detail_response.context["asset"].pk, asset.pk)

        qr_response = self.client.get(
            reverse("assets:qr", kwargs={"asset_id": asset.pk}),
            secure=True,
            HTTP_HOST="example.test",
        )
        expected_url = f"https://example.test{detail_path}"
        expected_svg = segno.make_qr(expected_url).svg_inline(scale=4)

        self.assertEqual(qr_response.status_code, 200)
        self.assertEqual(qr_response["Content-Type"], "image/svg+xml")
        self.assertEqual(qr_response.content.decode(), expected_svg)
        for business_value in (asset.asset_code, asset.name, asset.model):
            self.assertNotIn(business_value, qr_response.content.decode())

        invalid_host_response = self.client.get(
            reverse("assets:qr", kwargs={"asset_id": asset.pk}),
            HTTP_HOST="untrusted.example",
        )
        self.assertEqual(invalid_host_response.status_code, 400)

    @override_settings(ASSET_PUBLIC_ORIGIN="https://factory.example")
    def test_qr_uses_configured_public_origin_instead_of_incoming_host_and_port(self):
        asset = Asset.objects.create(
            asset_code="P-102",
            name="Air pump",
            model="A2",
            location="South",
            commissioning_year=2024,
            owner_name="Owner B",
        )
        detail_path = reverse("assets:detail", kwargs={"asset_id": asset.pk})

        response = self.client.get(
            reverse("assets:qr", kwargs={"asset_id": asset.pk}),
            secure=True,
            HTTP_HOST="example.test:4444",
        )

        expected_svg = segno.make_qr(f"https://factory.example{detail_path}").svg_inline(scale=4)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content.decode(), expected_svg)

    def test_asset_values_are_html_escaped(self):
        asset = Asset.objects.create(
            asset_code="P-101",
            name="<script>alert(1)</script>",
            model="A1",
            location="North",
            commissioning_year=2024,
            owner_name="Owner A",
        )

        response = self.client.get(
            reverse("assets:detail", kwargs={"asset_id": asset.pk})
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "&lt;script&gt;alert(1)&lt;/script&gt;")
        self.assertNotContains(response, "<script>")
