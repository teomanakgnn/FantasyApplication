"""Ortak baglantilari: FantasyPros kodu, aciklama ve rel="sponsored" birlikte durmali; Pro uyeye cikmaz."""
import re

import pytest

from web.core import templates

TPL = templates.env.get_template("partials/partner.html")


@pytest.mark.parametrize("page", ["trade", "waiver"])
def test_fantasypros_link_is_tagged_and_disclosed(page):
    html = TPL.render(partner=page)
    href = re.search(r'href="(https://www\.fantasypros\.com/[^"]+)"', html).group(1)
    assert href.endswith("?partner=hooplife")
    assert 'rel="sponsored noopener"' in html and "Affiliate link" in html and "/privacy#affiliate" in html
    assert "fantasypros" not in TPL.render(partner=page, pro=True).lower()
    assert "fantasypros" in TPL.render(partner=page, pro=True, site_admin=True).lower()


@pytest.mark.parametrize("page", ["grid", "82-0"])
def test_basketball_fans_link(page):
    html = TPL.render(partner=page)
    assert 'href="https://thebasketballfans.com/"' in html and "Affiliate" not in html
