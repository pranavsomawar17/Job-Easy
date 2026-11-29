import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.api.routes import _canonical_filter, _country_filter_values


def test_country_codes_and_names_share_a_canonical_filter():
    assert _canonical_filter("India") == "india"
    assert _canonical_filter("IN") == "india"
    assert _canonical_filter("IND") == "india"
    assert _country_filter_values("IN") == {"india", "in", "ind", "bharat"}


def test_common_filter_variants_are_normalised():
    assert _canonical_filter("AI/ML") == "artificial intelligence machine learning"
    assert _canonical_filter("AI & ML") == "artificial intelligence machine learning"
    assert _canonical_filter("on-site") == "on site"
    assert _canonical_filter("onsite") == "on site"
    assert _canonical_filter("not disclosed") == "undisclosed"
    assert _canonical_filter("full time") == "full_time"
