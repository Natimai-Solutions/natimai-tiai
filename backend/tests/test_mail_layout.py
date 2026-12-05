"""The HTML twin of a mail (``notification.layout``): derived from its plain
text, so the two alternatives say the same thing; what the text carries is
data, never markup."""

import re

from app.features.notification.layout import Tone, html_mail

DIGEST = "\n".join(
    [
        "2 point(s) à traiter en priorité aujourd'hui.",
        "",
        "ÉTAT COURANT",
        "  Redémarrage requis : 9 poste(s) (+2 depuis hier)",
        "",
        "MENACES ACTIVES",
        "  • PC-12 — 2 menace(s) active(s)",
        "  … et 4 autre(s) poste(s)",
        "",
        "VOS TÂCHES",
        "    • PC-OLD — Écran",
        "      Clavier",
        "  Voir vos tâches : https://tiai.test/#/tasks",
        "",
        "Ouvrir la console : https://tiai.test",
        "",
        "Vous recevez ce message parce que votre compte est réglé ainsi.",
    ]
)


def test_every_line_of_the_text_is_in_the_html():
    page = html_mail("Tia'i — parc du 04/12/2026", DIGEST, Tone.DAILY)
    for wording in (
        "2 point(s) à traiter en priorité aujourd&#x27;hui.",
        "ÉTAT COURANT",
        "Redémarrage requis",
        "9 poste(s) (+2 depuis hier)",
        "PC-12 — 2 menace(s) active(s)",
        "… et 4 autre(s) poste(s)",
        "Vous recevez ce message parce que",
    ):
        assert wording in page
    # The console's name is the band, the rest of the subject the title.
    assert ">Parc du 04/12/2026</div>" in page


def test_a_section_title_a_value_and_a_continuation_are_laid_out():
    page = html_mail("s", DIGEST, Tone.DAILY)
    assert "<h2" in page and ">MENACES ACTIVES</h2>" in page
    # « label : value »: the value stands out.
    assert "<strong>9 poste(s) (+2 depuis hier)</strong>" in page
    # A line aligned under a bullet's text continues it.
    assert "PC-OLD — Écran<br>Clavier" in page


def test_the_last_named_link_is_the_button_the_others_are_links():
    page = html_mail("s", DIGEST, Tone.DAILY)
    button = page.index(">Ouvrir la console</a>")
    link = page.index("Voir vos tâches &rarr;</a>")
    assert link < button
    assert 'href="https://tiai.test/#/tasks"' in page
    assert 'href="https://tiai.test"' in page
    # The button carries the tone's colour; the URL itself is not printed.
    assert "border-radius:6px" in page[button - 400 : button]
    assert ">https://tiai.test<" not in page


def test_each_cadence_has_its_colour():
    band = re.compile(r'<td style="background:(#[0-9a-f]{6});padding:18px 28px')
    colours = {
        tone: band.search(html_mail("s", "Un texte.\n\nPourquoi.", tone)).group(1)
        for tone in Tone
    }
    assert len(set(colours.values())) == len(Tone)


def test_what_the_text_carries_is_escaped():
    text = "\n".join(
        [
            'Le poste <script>alert("x")</script> a parlé.',
            "",
            "  • <img src=x onerror=1> — sévérité <b>High</b>",
            "",
            'Consignes : voir https://exemple.test/a?b=1&c="><script>',
            "",
            "Pied.",
        ]
    )
    page = html_mail('Sujet <b>"x"</b>', text, Tone.URGENT)
    assert "<script" not in page and "<img" not in page and "<b>" not in page
    assert "&lt;script&gt;" in page
    # A URL stops at a quote: nothing after it reaches the attribute.
    assert 'href="https://exemple.test/a?b=1&amp;c="' in page


def test_the_account_mail_keeps_its_last_paragraph_in_the_body():
    """A reset link's expiry is part of the mail, not a footnote."""
    text = "Vous avez demandé.\n\nhttps://tiai.test/reset?token=abc\n\nCe lien expire."
    page = html_mail("s", text, Tone.ACCOUNT)
    assert "font-size:12px;line-height:18px" not in page
    assert 'href="https://tiai.test/reset?token=abc"' in page


def test_typed_capitals_inside_a_paragraph_are_not_a_title():
    text = "Marie vous demande.\n\nConsignes :\nURGENT\nvoir l'écran\n\nPied."
    assert "<h2" not in html_mail("s", text, Tone.ACTION)
