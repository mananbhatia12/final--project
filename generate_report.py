"""Generate the final PDF project report."""

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, PageBreak,
    Table, TableStyle, Image,
)


OUT = "StudentID_Lastname_AP.pdf"


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(colors.grey)
    canvas.drawString(2 * cm, 1.2 * cm, "Wooden Table Production Line")
    canvas.drawRightString(A4[0] - 2 * cm, 1.2 * cm, str(doc.page))
    canvas.restoreState()


def title_page(story, styles):
    story.append(Spacer(1, 4 * cm))
    title = ParagraphStyle("TitleCenter", parent=styles["Title"],
                           alignment=TA_CENTER, fontSize=22, leading=28)
    story.append(Paragraph("Advanced Programming Project", title))
    story.append(Spacer(1, 0.6 * cm))
    story.append(Paragraph("Wooden Table Production Line", styles["Heading1"]))
    story[-1].style = ParagraphStyle("sub", parent=styles["Heading1"],
                                     alignment=TA_CENTER, textColor=colors.HexColor("#d35400"))
    story.append(Spacer(1, 1.2 * cm))
    story.append(Paragraph("StudentID_Lastname_AP", title))
    story.append(Spacer(1, 0.8 * cm))
    story.append(Paragraph("SRH Applied Mechatronics<br/>2026", title))
    story.append(PageBreak())


def build():
    doc = SimpleDocTemplate(OUT, pagesize=A4,
                            rightMargin=2*cm, leftMargin=2*cm,
                            topMargin=2*cm, bottomMargin=2*cm)
    styles = getSampleStyleSheet()
    story = []
    title_page(story, styles)

    story += [
        Paragraph("1. Introduction", styles["Heading1"]),
        Paragraph(
            "This project implements a simulated production line for wooden tables. "
            "The selected product consists of four primary components: a tabletop, four legs "
            "assembled as one leg set, an apron, and screws. The line contains component "
            "manufacturing and incoming quality control, table assembly, wood finishing, "
            "final quality inspection, and packaging.",
        ),
        Spacer(1, 0.4*cm),
        Paragraph("Production concept", styles["Heading2"]),
        Table([
            ["Stage", "Input", "Output", "Defect condition"],
            ["Make tabletop", "Raw wood", "Tabletop", "Crack or dimensional defect"],
            ["Make legs", "Leg stock", "Leg set", "Splinter or dimensional defect"],
            ["Make apron", "Apron stock", "Apron", "Warp or dimensional defect"],
            ["Make screws", "Fastener stock", "Screw set", "Missing or defective fastener"],
            ["Component QC", "Each component", "Accepted component", "Quality grade is defective"],
            ["Assembly", "Four components", "Unfinished table", "Random assembly joint failure"],
            ["Finishing", "Table", "Finished table", "Surface finish defect"],
            ["Final QC", "Finished table", "Good/rejected table", "Incomplete or failed quality"],
            ["Packaging", "Good table", "Packaged table", "No automatic rejection"],
        ], colWidths=[3*cm, 3*cm, 3*cm, 6*cm], repeatRows=1,
           style=TableStyle([
               ("BACKGROUND",(0,0),(-1,0),colors.HexColor("#d35400")),
               ("TEXTCOLOR",(0,0),(-1,0),colors.white),
               ("GRID",(0,0),(-1,-1),0.5,colors.grey),
               ("FONTNAME",(0,0),(-1,0),"Helvetica-Bold"),
               ("FONTSIZE",(0,0),(-1,-1),8),
               ("VALIGN",(0,0),(-1,-1),"TOP"),
           ])),
        PageBreak(),
    ]

    story += [
        Paragraph("2. Backend implementation", styles["Heading1"]),
        Paragraph(
            "The backend in <b>prod.py</b> follows object-oriented principles. Quality is "
            "represented by an enumeration, components and tables use dataclasses, and "
            "every production stage inherits from an abstract Station base class.",
        ),
        Paragraph("2.1 Domain model", styles["Heading2"]),
        Paragraph(
            "A <i>WoodenTable</i> stores a serial number, its four components, final quality "
            "state, finish status, packaging status, and defect reasons. This design makes "
            "defect diagnosis explicit rather than reporting only a pass/fail value.",
        ),
        Paragraph("2.2 Defect handling", styles["Heading2"]),
        Paragraph(
            "Component makers create parts with random quality according to configurable "
            "defect rates. Component QC discards defective parts and adds a rejected count "
            "to the relevant station. Assembly may generate a joint-failure defect. Finishing "
            "may generate a surface-finish defect. Final QC rejects incomplete or defective "
            "tables and preserves the exact rejection reason.",
        ),
        Paragraph("2.3 Statistics and control", styles["Heading2"]),
        Paragraph(
            "The ProductionLine keeps queues for accepted components and performs one complete "
            "assembly cycle only when four components are available. The run method continues "
            "until the requested number of good tables is shipped. The HMI uses the same classes "
            "through the <i>InstrumentedLine</i> subclass.",
        ),
        PageBreak(),
    ]

    story += [
        Paragraph("3. Human-machine interface", styles["Heading1"]),
        Paragraph(
            "The Tkinter HMI provides start, stop, and reset controls. It displays live counters "
            "for assembled tables and rejects. The pipeline canvas highlights the active station "
            "and uses component-specific colors. The rejection table lists item, station, and reason.",
        ),
        Paragraph("Control behavior", styles["Heading2"]),
        Paragraph(
            "<b>Start</b> clears counters and begins a background production thread. "
            "<b>Stop</b> sets an event that is checked before the next stage and before each "
            "new assembly. <b>Reset</b> clears visual counters and the rejection log.",
        ),
        Paragraph("Safety and responsiveness", styles["Heading2"]),
        Paragraph(
            "Production runs in a background thread so the HMI remains responsive. UI events are "
            "posted through a queue and consumed only by the Tkinter main thread. This prevents "
            "cross-thread Tkinter operations.",
        ),
        PageBreak(),
    ]

    story += [
        Paragraph("4. InfluxDB and Grafana", styles["Heading1"]),
        Paragraph(
            "InfluxDB and Grafana are optional Docker services. The HMI posts line protocol "
            "containing three fields: parts_produced, reject_count, and machine_state.",
        ),
        Paragraph("Docker deployment", styles["Heading2"]),
        Paragraph(
            "Running <b>docker compose up -d</b> starts InfluxDB on port 8086 and Grafana on "
            "port 3000. Docker Compose initializes the srh organization, wooden_tables bucket, "
            "and project token. Grafana is provisioned with the InfluxDB datasource and a "
            "Wooden Table Production dashboard.",
        ),
        Paragraph("Telemetry failure behavior", styles["Heading2"]),
        Paragraph(
            "The telemetry writer uses a one-second HTTP timeout and catches write failures. "
            "The manufacturing line does not stop if InfluxDB is offline. This separation makes "
            "telemetry a diagnostic feature rather than a production safety dependency.",
        ),
        PageBreak(),
    ]

    story += [
        Paragraph("5. Git, GitHub, Docker, and AI tools", styles["Heading1"]),
        Paragraph(
            "The project is intended for GitHub version control. Source changes should be committed "
            "in small, descriptive commits and pushed to a public or permitted private repository.",
        ),
        Paragraph("Docker", styles["Heading2"]),
        Paragraph(
            "Docker Compose provides a reproducible database and dashboard environment. No database "
            "installation is required on the development PC apart from Docker.",
        ),
        Paragraph("AI assistance", styles["Heading2"]),
        Paragraph(
            "GitHub Copilot / Copilot SDK was used to accelerate initial implementation, adapt the "
            "reference ball-pen structure to wooden tables, and generate infrastructure boilerplate.",
        ),
        Paragraph("AI prompt summary", styles["Heading2"]),
        Paragraph(
            "Key prompts requested an OOP Python production line, Tkinter HMI, InfluxDB/Grafana "
            "integration, unit tests, and this report. Generated code was reviewed and corrected "
            "for table-specific component names, finishing behavior, reset behavior, and offline "
            "telemetry. Benefits included speed and a consistent structure; limitations included "
            "the need for local syntax, import, and behavior verification.",
        ),
        Paragraph("Project website", styles["Heading2"]),
        Paragraph(
            "The <b>index.html</b> file describes the product, technology stack, and run procedure. "
            "It can be hosted directly with GitHub Pages.",
        ),
        PageBreak(),
    ]

    story += [
        Paragraph("6. Testing", styles["Heading1"]),
        Paragraph(
            "The focused unit tests in <b>test_prod.py</b> verify component rejection, the "
            "completeness requirement for all four components, assembly joint failure, and "
            "repeated target production.",
        ),
        Paragraph("Validation commands", styles["Heading2"]),
        Table([
            ["Command", "Purpose"],
            ["python prod.py", "Run backend-only terminal simulation"],
            ["python hmi.py", "Start the graphical HMI"],
            ["python -m unittest -v", "Execute unit tests"],
            ["python anim.py", "Generate the project GIF"],
            ["docker compose up -d", "Start InfluxDB and Grafana"],
            ["python generate_report.py", "Generate this PDF"],
        ], colWidths=[6*cm, 9*cm], style=TableStyle([
            ("BACKGROUND",(0,0),(1,0),colors.HexColor("#14213d")),
            ("TEXTCOLOR",(0,0),(1,0),colors.white),
            ("GRID",(0,0),(-1,-1),0.5,colors.grey),
            ("FONTNAME",(0,0),(1,0),"Helvetica-Bold"),
            ("VALIGN",(0,0),(-1,-1),"TOP"),
        ])),
        Paragraph("Test result", styles["Heading2"]),
        Paragraph(
            "Tests should be run before submission. The report documents the expected behavior "
            "and provides a reproducible command for local verification.",
        ),
        PageBreak(),
    ]

    story += [
        Paragraph("7. Conclusion", styles["Heading1"]),
        Paragraph(
            "The solution demonstrates an extensible manufacturing simulation. Its strengths are "
            "clear component and station abstractions, visible HMI state, explicit rejection "
            "reasons, reproducible Docker telemetry, and separation between the backend and UI.",
        ),
        Paragraph("Weaknesses", styles["Heading2"]),
        Paragraph(
            "The process uses probabilistic pseudo-random defects rather than real sensor data. "
            "It is not synchronized with a real PLC or conveyor. Component timing is simulated "
            "and not based on physical cycle-time measurements. Telemetry also has no persistent "
            "UI retry queue.",
        ),
        Paragraph("Further development", styles["Heading2"]),
        Paragraph(
            "Future work could add configurable defect rates, recipes, a persistent database "
            "for work orders, operator authentication, PLC/OPC UA communication, alarm handling, "
            "maintenance schedules, and traceability. Industrial operation would require "
            "electrical isolation, emergency-stop integration, cybersecurity controls, validation, "
            "backup and recovery, and documented safety procedures.",
        ),
        Paragraph("Overall assessment", styles["Heading2"]),
        Paragraph(
            "The project meets the assignment's technical structure: a Python backend, graphical "
            "frontend, database and dashboard integration, at least four product components, "
            "quality control, git documentation, and a project website.",
        ),
        PageBreak(),
    ]

    story += [
        Paragraph("Appendix A: AI-generated implementation disclosure", styles["Heading1"]),
        Paragraph("<b>Tool used:</b> GitHub Copilot / Copilot SDK"),
        Paragraph("<b>Relevant prompt 1:</b> Create an object-oriented wooden-table production line based on the supplied ball-pen reference."),
        Paragraph("<b>Relevant prompt 2:</b> Add a Tkinter HMI with start, stop, reset, counters, pipeline visualization, and rejection reasons."),
        Paragraph("<b>Relevant prompt 3:</b> Add InfluxDB and Grafana Docker infrastructure."),
        Paragraph("<b>Relevant prompt 4:</b> Add tests and generate project documentation."),
        Paragraph("<b>Correction steps:</b> The generated names were converted from pen components to table components; finishing became a separate station; reset behavior was added; and telemetry was made optional."),
        Spacer(1, 0.5*cm),
        Paragraph("Appendix B: Submission checklist", styles["Heading1"]),
        Table([
            ["Item", "Location"],
            ["Backend", "prod.py"],
            ["Frontend", "hmi.py"],
            ["InfluxDB/Grafana", "docker-compose.yml"],
            ["Tests", "test_prod.py"],
            ["Website", "index.html"],
            ["AI disclosure", "AI_DISCLOSURE.md"],
            ["Run instructions", "README.md"],
            ["Final PDF", OUT],
        ], colWidths=[5*cm, 10*cm], style=TableStyle([
            ("BACKGROUND",(0,0),(-1,0),colors.HexColor("#14213d")),
            ("TEXTCOLOR",(0,0),(-1,0),colors.white),
            ("GRID",(0,0),(-1,-1),0.5,colors.grey),
            ("FONTNAME",(0,0),(-1,0),"Helvetica-Bold"),
        ])),
    ]

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    print(f"Generated {OUT}")


if __name__ == "__main__":
    build()
