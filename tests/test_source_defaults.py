from mdcx.config.enums import Language, Website
from mdcx.config.models import Config
from mdcx.config.sources import DEFAULT_SITE_GROUPS, PREVIOUS_FIELD_SITES, PREVIOUS_SITE_GROUPS
from mdcx.gen.field_enums import CrawlerResultFields as Fields


def previous_config():
    data = Config().model_dump(mode="json")
    for group, sites in PREVIOUS_SITE_GROUPS.items():
        data[group] = sites.copy()
    for field, order in PREVIOUS_FIELD_SITES.items():
        data["field_configs"][field]["site_prority"] = order.copy()
    return data


def test_upgrade_all_default_sources_once():
    data = previous_config()
    assert Config.update(data)
    assert Config.model_validate(data) == Config()
    assert not Config.update(data)


def test_upgrade_preserves_custom_groups_order_language_and_empty_fields():
    data = previous_config()
    data["website_youma"].remove("avwho")
    data["website_fc2"] = []
    fields = data["field_configs"]
    fields["actors"]["site_prority"].reverse()
    fields["tags"]["site_prority"] = []
    fields["outline"].update(language="zh_tw", translate=False)
    assert Config.update(data)
    config = Config.model_validate(data)
    assert Website.AVWHO not in config.website_youma
    assert not config.website_fc2
    assert config.website_guochan == {Website.HSCANGKU}
    assert config.get_field_config(Fields.ACTORS).site_prority == PREVIOUS_FIELD_SITES[Fields.ACTORS][::-1]
    assert config.get_field_config(Fields.TAGS).site_prority == []
    outline = config.get_field_config(Fields.OUTLINE)
    assert outline.language == Language.ZH_TW and not outline.translate
    assert outline.site_prority == Config().get_field_config(Fields.OUTLINE).site_prority
    assert not Config.update(data)


def test_sparse_config_uses_independent_default_lists():
    data = {"website_fc2": ["fc2"]}
    Config.update(data)
    config = Config.model_validate(data)
    assert config.field_configs == Config().field_configs
    config.website_youma.clear()
    config.get_field_config(Fields.OUTLINE).site_prority.clear()
    assert Config().website_youma
    assert config.get_field_config(Fields.ORIGINALPLOT).site_prority


def test_each_default_group_has_a_title_source_and_no_unreachable_sites():
    config = Config()
    for group in DEFAULT_SITE_GROUPS:
        enabled = getattr(config, group)
        assert enabled.intersection(config.get_field_config(Fields.TITLE).site_prority)
        assert not enabled.intersection({Website.DMM, Website.JAVDB, Website.MGSTAGE, Website.PRESTIGE})
        assert all(any(site in field.site_prority for field in config.field_configs.values()) for site in enabled)
    for field in config.field_configs.values():
        assert len(field.site_prority) == len(set(field.site_prority))
