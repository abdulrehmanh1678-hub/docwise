"""Write the two sample PDFs from the text below. Needs reportlab (in the dev extras)."""

from pathlib import Path

from reportlab.lib.pagesizes import A5
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

OUT = Path(__file__).parent.parent / "sample" / "documents"

FIRING = (
    "Kiln firing service",
    [
        (
            "Who it is for",
            "Potters who work at home can bring their pieces to us for firing. You do not have to be a "
            "member. Bring your work to the back door between 10:00 and 12:00 on a Tuesday or a Friday.",
        ),
        (
            "What we fire",
            "We offer a bisque firing to 1000°C and a stoneware glaze firing to 1240°C. Both are in electric "
            "kilns. We do not offer gas, wood or salt firing.",
            "Raku firing happens outdoors on the last Saturday of each month from April to October. A raku place "
            "costs £30 and covers three small pots.",
        ),
        (
            "Prices",
            "We charge by the shelf. A half shelf costs £14 for bisque and £19 for glaze. A full shelf costs £26 "
            "for bisque and £35 for glaze. A shelf is 45 cm wide, 40 cm deep and 20 cm high.",
            "Hiring a whole kiln costs £110 for bisque and £150 for glaze.",
        ),
        (
            "How long it takes",
            "Your work is ready within ten days. If you need it sooner, a priority firing takes four days and "
            "adds £12 to the price.",
        ),
        (
            "Before you bring your work",
            "Pieces must be completely dry. A damp pot can explode and damage the pots next to it. Leave the "
            "bottom 3 mm of each pot free of glaze, so that it does not stick to the shelf.",
            "Write your initials and the clay type on the base in pencil or underglaze. We do not fire clay that "
            "we cannot identify.",
        ),
        (
            "If something goes wrong",
            "We take care, but firing always carries some risk, and we cannot pay for pieces that crack or warp "
            "in the kiln. If your work damages our shelves, we charge £18 for each shelf.",
        ),
    ],
)

MEMBERSHIP = (
    "Studio membership terms",
    [
        (
            "Choosing a membership",
            "The Weekday membership costs £75 a month. It gives you the studio during the day from Tuesday to "
            "Friday, until 18:00.",
            "The Full membership costs £120 a month. It gives you the studio whenever it is open, including "
            "evenings and weekends.",
            "Both include one shelf for your work and 10 kg of clay a month. Extra clay costs £14 for a 12.5 kg "
            "bag.",
        ),
        (
            "Before you join",
            "You need to be 18 or over. You also need to have finished our six-week course, or to show us that you "
            "can centre and throw on your own. The induction takes one hour and is free.",
        ),
        (
            "Firing for members",
            "Members pay £3 per kilogram of finished work for each firing. Members' work goes in the kiln every "
            "Thursday.",
        ),
        (
            "Paying",
            "We take payment by direct debit on the first day of each month. There is no joining fee. If a payment "
            "fails, we try again after five days and then pause your access until it is paid.",
        ),
        (
            "Pausing and leaving",
            "You can pause your membership for up to three months in any year. A paused membership costs £10 a "
            "month and keeps your shelf.",
            "To leave, give us 30 days' notice by email. There is no minimum term. Clear your shelf by your last "
            "day. We keep anything left behind for 14 days.",
        ),
        (
            "Guests",
            "A Full member may bring one guest a month free of charge. Guests may hand-build but may not use the "
            "wheels. Weekday members cannot bring guests.",
        ),
        (
            "Selling your work",
            "You may sell what you make here. We take 30% commission on members' work that we sell in our shop. "
            "You may not teach paying students in the studio.",
        ),
    ],
)


def footer(title: str):
    def draw(canvas, doc) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.drawString(56, 30, f"Larkspur Pottery Studio | {title}")
        canvas.drawRightString(A5[0] - 56, 30, f"Page {doc.page}")
        canvas.restoreState()

    return draw


def write(name: str, title: str, sections: list[tuple[str, ...]]) -> None:
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    body.fontSize, body.leading, body.spaceAfter = 11, 16, 8
    story = [Paragraph(title, styles["Title"]), Spacer(1, 12)]
    for heading, *paragraphs in sections:
        story.append(Paragraph(heading, styles["Heading2"]))
        story += [Paragraph(text, body) for text in paragraphs]
    doc = SimpleDocTemplate(
        str(OUT / name), pagesize=A5, title=title, author="Larkspur Pottery Studio", invariant=1,
        leftMargin=56, rightMargin=56, topMargin=56, bottomMargin=64,
    )  # fmt: skip
    doc.build(story, onFirstPage=footer(title), onLaterPages=footer(title))


if __name__ == "__main__":
    write("kiln-firing-service.pdf", *FIRING)
    write("membership-terms.pdf", *MEMBERSHIP)
