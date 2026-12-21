import hashlib
import json

from django import forms
from django.core.exceptions import ValidationError

from apps.assets.models import Asset, normalize_asset_code


class AssetForm(forms.ModelForm):
    class Meta:
        model = Asset
        fields = (
            "asset_code",
            "name",
            "model",
            "location",
            "commissioning_year",
            "owner_name",
            "production_line",
            "process",
            "manufacturer",
        )
        labels = {
            "asset_code": "设备编号",
            "name": "设备名称",
            "model": "型号",
            "location": "位置",
            "commissioning_year": "投用年份",
            "owner_name": "设备责任人",
            "production_line": "所属产线",
            "process": "所属工序",
            "manufacturer": "制造商",
        }

    def clean_asset_code(self):
        asset_code = self.cleaned_data["asset_code"].strip()
        matches = Asset.objects.filter(asset_code_key=normalize_asset_code(asset_code))
        if self.instance.pk:
            matches = matches.exclude(pk=self.instance.pk)
        if matches.exists():
            raise ValidationError("设备编号已存在。")
        return asset_code


class AssetUpdateForm(AssetForm):
    edit_token = forms.CharField(widget=forms.HiddenInput, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Bind to the original editable values too, even if the clock repeats
        # or a bulk edit did not advance updated_at.
        state = [
            str(self.instance.pk),
            self.instance.updated_at.isoformat(),
            *(self.initial[name] for name in self.Meta.fields),
        ]
        self.initial["edit_token"] = hashlib.sha256(json.dumps(state).encode()).hexdigest()

    def clean(self):
        values = super().clean()
        if values.get("edit_token") != self.initial["edit_token"]:
            raise ValidationError("设备资料已变更或页面版本无效。请保留修改内容，重新加载后核对。")
        return values


class AssetImportForm(forms.Form):
    workbook = forms.FileField(label="选择 XLSX 文件")
