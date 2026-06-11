# Requirements Document

## Introduction

This feature delivers a locally hosted web page that displays the App's Architecture Document (sourced from the internal Amazon wiki page "RingCIBotCommitChecker / Documentation / Designs / System-Design"). The page renders the document with strict Brand_Kit styling and gives the user three actions in the header: edit the document in-browser, download the document as PDF, and download the document as a Word (.docx) file. The page is served by the existing locally running rdr-dashboard Flask application as a new route, so users access the same document inside the tool they already run locally.

Because the wiki source is internal-only and cannot be fetched by the application at runtime, the document content is stored locally and edited in-browser. The first load uses a seeded local copy of the wiki content; subsequent edits are persisted to local storage on disk.

In addition to viewing, editing, and exporting the Architecture Document, the same page (or a sibling page hosted by the same Flask blueprint) lets users author the system's High-Level Design (HLD) and Low-Level Design (LLD) AWS architecture diagrams using only the official AWS Architecture Icons set, with AWS-standard connector style and labeling. The diagrams are persisted locally as canonical files (default: draw.io/mxgraph XML) under `app/data/architecture_diagrams/`, can be downloaded as PNG and SVG image files, and are embedded into the PDF and Word document exports so the Architecture Document remains self-contained. The diagrams reflect the current architecture after the SLA Engine and Slack Notification engine have been removed.

### Open Items for Confirmation

These items are captured here so they can be confirmed or revised during requirements review. Unless overridden, the requirements below assume the listed defaults.

1. **Initial content source.** Default assumption: the user pastes the initial Architecture Document content (Markdown) into the Document_Editor on first run, and the application persists it to a local file at `app/data/architecture_doc.md`. Alternatives: bundling a pre-seeded copy, or one-time file upload at startup.
2. **Brand Kit specifics.** Default assumption: the Brand_Kit is the Ring brand (primary blue `#1998D5`, dark `#0D2C54`, white `#FFFFFF`, system sans typography stack matching the existing rdr-dashboard, Ring logo). Exact tokens (hex codes, font files, logo asset) need to be supplied as a Brand_Kit asset bundle before implementation.
3. **Flask integration.** Default assumption: this feature is added as a new Flask blueprint inside the existing rdr-dashboard app rather than a separate static page, so it shares authentication and the same `python run.py` startup.
4. **Document content format.** Default assumption: Markdown is the canonical stored format; the Document_Editor edits Markdown, and exporters render Markdown to PDF and DOCX. Alternative: HTML/rich-text WYSIWYG only.
5. **AWS Architecture Icons source.** Default assumption: the official AWS Architecture Icons asset bundle (latest stable release) is extracted into `app/static/aws-icons/` with subfolders that mirror the official AWS category groupings (Compute, Storage, Database, Networking, Security, Management, Application Integration, Analytics, Containers, and the remaining official categories) and is served as static assets by the Local_Server. Alternatives: bundle a curated subset of the same icon set; or pull the asset bundle from AWS at install time and extract into the same on-disk location.
6. **Diagram authoring engine.** Default assumption: an embedded draw.io/mxgraph editor (self-hosted, no external network calls) is used because it has a built-in AWS shape library and produces draw.io XML as its native format. Alternatives: a custom SVG canvas with drag/drop and connector routing implemented in this application; or Mermaid with an AWS icon plugin.
7. **Diagram canonical format.** Default assumption: draw.io XML is the canonical stored format, with the HLD_Diagram persisted at `app/data/architecture_diagrams/hld.drawio` and the LLD_Diagram persisted at `app/data/architecture_diagrams/lld.drawio`; PNG and SVG image files are generated on demand from the canonical XML.
8. **Embedding diagrams in PDF and DOCX exports.** Default assumption: the latest successfully exported PNG of each of the HLD_Diagram and the LLD_Diagram is embedded into the PDF and DOCX exports at full page width, captioned "High-Level Design" and "Low-Level Design" respectively, at the positions marked by `<!-- diagram:hld -->` and `<!-- diagram:lld -->` placeholder comments inside the Markdown Document_Content.

## Glossary

- **Architecture_Doc_Viewer**: The web page that renders, edits, and exports the Architecture Document.
- **Local_Server**: The locally running rdr-dashboard Flask application that serves the Architecture_Doc_Viewer.
- **Document_Content**: The current canonical Markdown text and structure of the Architecture Document, including headings, paragraphs, lists, tables, code blocks, and inline formatting.
- **Document_Editor**: The in-browser component that allows the user to modify Document_Content while preserving structure.
- **PDF_Exporter**: The component that generates a PDF file from Document_Content.
- **DOCX_Exporter**: The component that generates a Word (.docx) file from Document_Content.
- **Brand_Kit**: The fixed visual identity (colors, typography, logo, spacing, button styles) that the Architecture_Doc_Viewer and exported files must apply without deviation.
- **Document_Store**: The on-disk location under `app/data/` where Document_Content is persisted between runs of the Local_Server.
- **Loopback_Interface**: The local host network interface (`127.0.0.1` / `::1`) on the machine running the Local_Server.
- **Visible_Textual_Content**: The concatenation, in reading order, of text extracted from a document's body, headers, and footers, with Unicode NFC normalization applied and runs of whitespace collapsed to a single space within each paragraph.
- **Structural_Equivalence**: Two Document_Content values are structurally equivalent when, after Unicode NFC normalization, they have the same sequence of headings (level + text), the same ordered and unordered list items in the same positions, the same tables with the same rows, columns, and cell text, the same fenced code block raw contents in the same positions, and the same paragraph texts in the same positions.
- **AWS_Icon_Palette**: The categorized inventory of official AWS Architecture Icons made available to the Diagram_Canvas, sourced from a known on-disk location served by the Local_Server.
- **AWS_Standard_Symbol**: An icon from the official AWS Architecture Icons set, used unmodified (no recoloring, no redrawing, no substitution) on a Diagram_Canvas.
- **Diagram_Canvas**: The in-browser drawing surface that hosts an HLD_Diagram or LLD_Diagram and accepts drag-and-drop placement, connector routing, labeling, and grouping operations from the AWS_Icon_Palette.
- **Diagram_Store**: The on-disk location under `app/data/architecture_diagrams/` where the HLD_Diagram and LLD_Diagram canonical files are persisted between runs of the Local_Server.
- **HLD_Diagram**: The diagram representing the high-level architecture (services, VPCs, regions, availability zones, primary data flows) authored on a Diagram_Canvas and persisted in the Diagram_Store.
- **Image_Exporter**: The component that generates PNG and SVG image files of an HLD_Diagram or LLD_Diagram from the diagram's canonical form.
- **LLD_Diagram**: The diagram representing the low-level architecture (protocols, ports, IAM principals, instance and runtime types, fine-grained data flows) authored on a Diagram_Canvas and persisted in the Diagram_Store.
- **Visible_Diagram_Content**: The set of placed AWS_Standard_Symbol nodes (with their categories and labels), the connectors between them (with directionality and labels), and the group/container boundaries (with labels), considered in canonical sort order, of an HLD_Diagram or LLD_Diagram.

## Requirements

### Requirement 1: View Architecture Document Locally

**User Story:** As a developer working on the App, I want to view the Architecture Document on a locally hosted page, so that I can read the system design without depending on internal wiki access.

#### Acceptance Criteria

1. WHEN the user navigates to the Architecture_Doc_Viewer route over the Loopback_Interface, THE Local_Server SHALL render the latest seeded Document_Content as HTML and SHALL return the response within 3 seconds.
2. THE Local_Server SHALL bind the Architecture_Doc_Viewer route to the Loopback_Interface only and SHALL NOT accept connections to that route from any non-loopback network interface.
3. THE Architecture_Doc_Viewer SHALL preserve the complete hierarchical structure of Document_Content when rendering to HTML, including headings at levels 1 through 6, nested ordered and unordered lists, tables with header and body rows, fenced code blocks with line breaks and indentation preserved, and inline emphasis (bold, italic, inline code, links), with one-to-one correspondence in order and nesting depth between Document_Content and the rendered HTML.
4. IF any structural element of Document_Content cannot be preserved during HTML rendering, THEN THE Architecture_Doc_Viewer SHALL fail the render, SHALL return an error response identifying the element type and its position within Document_Content, SHALL NOT display a partial document, and SHALL leave the persisted Document_Content unchanged.
5. THE Architecture_Doc_Viewer SHALL render the Document_Editor entry point as an interactive, enabled control on every successful response, in both the empty document state and the seeded document state.
6. WHILE Document_Content has not yet been seeded, THE Architecture_Doc_Viewer SHALL render an empty content area with the Document_Editor entry point enabled and ready to accept user input so the user can add content.
7. IF a request for an Architecture_Doc_Viewer route arrives on a non-loopback network interface, THEN THE Local_Server SHALL reject the request with an error response and SHALL NOT include any Document_Content in the response body.

### Requirement 2: Brand Kit Compliance

**User Story:** As a brand owner, I want the page to follow the Brand_Kit exactly, so that the Architecture Document presentation matches corporate identity with no deviation.

#### Acceptance Criteria

1. WHERE all Brand_Kit assets have loaded successfully before first render, THE Architecture_Doc_Viewer SHALL apply the Brand_Kit-defined color tokens with zero deviation to page background, body text, headings (H1 through H6), link default state, link hover state, link visited state, link focus-visible state, link active state, button background and text, table borders, table header cell background, code block background, and inline code background.
2. WHERE all Brand_Kit assets have loaded successfully before first render, THE Architecture_Doc_Viewer SHALL apply the Brand_Kit-defined typography (font family, weight, size, and line height) to H1, H2, H3, H4, H5, H6, body paragraphs, list items, table cells, and code blocks per the Brand_Kit mapping, with no font value used outside the Brand_Kit.
3. WHERE all Brand_Kit assets have loaded successfully before first render, THE Architecture_Doc_Viewer SHALL display the Brand_Kit logo in the page header at the Brand_Kit-defined pixel width and height with original aspect ratio preserved and with the Brand_Kit-defined four-sided clear-space, and SHALL apply the Brand_Kit-defined alternative text.
4. WHERE all Brand_Kit assets have loaded successfully before first render, THE Architecture_Doc_Viewer SHALL apply the Brand_Kit-defined button styles (color, border radius, padding, focus-visible state, hover state, active state, and disabled state) with zero deviation to the Edit, Download PDF, and Download Word Document buttons.
5. WHERE all Brand_Kit assets have loaded successfully before first render, THE Architecture_Doc_Viewer SHALL apply the Brand_Kit-defined spacing scale to the vertical margins between headings, paragraphs, lists, tables, and code blocks, and to the inner padding of tables and code blocks, with zero pixel deviation from the Brand_Kit values.
6. THE Local_Server SHALL classify a Brand_Kit asset (color token file, font file, or logo file) as missing IF the asset cannot be loaded successfully, fails format validation, or does not load within 5 seconds of the load attempt.
7. IF any Brand_Kit asset is classified as missing at runtime, THEN THE Local_Server SHALL log the missing asset, THE Architecture_Doc_Viewer SHALL render the affected element as a bordered placeholder containing visible identifying text naming the missing asset, and SHALL apply default fallback styles (system font, neutral colors per the Ring defaults, and standard spacing) to the surrounding content so the page remains readable.
8. THE Architecture_Doc_Viewer SHALL NOT use any color, font, or spacing value outside the Brand_Kit on the success path, and SHALL NOT use any value outside the Ring defaults on the fallback path; any value declared elsewhere in the codebase SHALL be sourced from the Brand_Kit asset bundle.

### Requirement 3: Edit Document In-Browser

**User Story:** As a document maintainer, I want to edit the Architecture Document directly in the browser, so that I can update content without using external tools.

#### Acceptance Criteria

1. WHILE the page is in view mode, THE Architecture_Doc_Viewer SHALL display an Edit button in the page header that is operable via mouse click and keyboard activation.
2. WHEN the user activates the Edit button, THE Document_Editor SHALL transition the page into editable mode within 2 seconds and SHALL load the current Document_Content in its canonical Markdown form into an editor surface that exposes the raw Markdown text for modification.
3. WHILE the Document_Editor is in editable mode, THE Document_Editor SHALL allow modification of Markdown headings (levels 1 through 6), paragraphs, ordered and unordered lists, tables, fenced code blocks, and inline formatting including bold, italic, inline code, and links.
4. WHILE the Document_Editor is in editable mode, THE Document_Editor SHALL display a Save action and a Cancel action that are both visible without scrolling and operable via mouse click and keyboard activation.
5. WHEN the user activates Save in the Document_Editor and the editor content size is within the allowed bounds, THE Local_Server SHALL persist the edited Markdown content to the Document_Store atomically such that the stored bytes equal the bytes submitted by the editor, and upon successful persistence THE Document_Editor SHALL return the page to view mode within 3 seconds displaying Document_Content rendered from the bytes written to the Document_Store.
6. WHEN the user activates Cancel in the Document_Editor and there are no unsaved edits, THE Document_Editor SHALL discard the editor surface and SHALL return the page to view mode displaying the previously saved Document_Content within 1 second.
7. IF the user activates Cancel in the Document_Editor while unsaved edits exist, THEN THE Document_Editor SHALL display a confirmation prompt requiring explicit user acknowledgement before discarding edits, and SHALL retain the editor surface contents until the user confirms discard.
8. IF a save operation fails because the Document_Store is unwritable or the write is rejected, THEN THE Local_Server SHALL return an error response identifying the failure cause, and THE Document_Editor SHALL remain in editable mode with the user's unsaved edits preserved verbatim in the editor surface and SHALL display a visible error indication describing the failure cause to the user.
9. IF the editor content submitted on Save is empty (zero bytes after trimming whitespace) or exceeds 5 megabytes, THEN THE Local_Server SHALL reject the save with an error response identifying the validation failure, and THE Document_Editor SHALL remain in editable mode with the user's edits preserved and SHALL display a visible error indication describing the validation failure.

### Requirement 4: Download as PDF

**User Story:** As a stakeholder, I want to download the Architecture Document as a PDF, so that I can share or archive a fixed-format copy.

#### Acceptance Criteria

1. WHILE the Architecture Document is loaded in the viewer, THE Architecture_Doc_Viewer SHALL display a Download PDF button in the page header that is visible and enabled for activation by mouse click, keyboard Enter key, and keyboard Space key.
2. WHEN the user activates the Download PDF button, THE PDF_Exporter SHALL begin generating a PDF file containing the Document_Content currently rendered in the viewer and SHALL complete generation within 30 seconds.
3. WHILE PDF generation is in progress, THE Architecture_Doc_Viewer SHALL display an in-progress indicator and SHALL disable the Download PDF button to prevent concurrent generation requests.
4. THE PDF_Exporter SHALL apply Brand_Kit colors, typography, and logo placement to the generated PDF, including the Brand_Kit primary and secondary colors on matching on-screen elements, the Brand_Kit heading and body fonts on matching on-screen text, and the Brand_Kit logo positioned per the Brand_Kit specification.
5. THE PDF_Exporter SHALL preserve the structure of Document_Content in the generated PDF, including headings (levels 1 through 6), ordered and unordered lists, tables, code blocks, and inline formatting (bold, italic, links, inline code).
6. WHEN PDF generation completes successfully, THE Architecture_Doc_Viewer SHALL initiate a browser download of the generated PDF using the filename pattern `architecture-YYYY-MM-DD.pdf` where `YYYY-MM-DD` is the export date in the server's local time zone, and SHALL NOT skip the download for any successfully generated PDF.
7. IF PDF generation fails for any reason, including exceeding the 30-second timeout, THEN THE PDF_Exporter SHALL return an error response identifying the failure cause, THE Architecture_Doc_Viewer SHALL NOT initiate a download, THE Architecture_Doc_Viewer SHALL display an error message to the user indicating that the PDF could not be generated, and THE Architecture_Doc_Viewer SHALL re-enable the Download PDF button so the user can retry.

### Requirement 5: Download as Word Document

**User Story:** As a stakeholder, I want to download the Architecture Document as a Word (.docx) file, so that I can edit it in Microsoft Word with corporate formatting preserved.

#### Acceptance Criteria

1. WHILE the Architecture Document is loaded in the viewer, THE Architecture_Doc_Viewer SHALL display a Download Word Document button in the page header that is visible and enabled for activation by mouse click, keyboard Enter key, and keyboard Space key.
2. WHEN the user activates the Download Word Document button, THE DOCX_Exporter SHALL begin generating a .docx file containing the Document_Content currently rendered in the viewer and SHALL abort generation if it does not complete within 30 seconds.
3. THE DOCX_Exporter SHALL map Document_Content headings to Word built-in heading styles such that headings at levels 1 through 6 map to Heading 1 through Heading 6 respectively, and headings at levels deeper than 6 map to Heading 6, so the file's navigation pane reflects the structure.
4. THE DOCX_Exporter SHALL apply Brand_Kit fonts and colors to text and headings, and SHALL place the Brand_Kit logo in the document header section so it appears on every page of the generated .docx.
5. THE DOCX_Exporter SHALL preserve, without silent dropping or conversion, ordered and unordered lists, tables, code blocks, and inline formatting (bold, italic, inline code, links) from Document_Content in the generated .docx.
6. WHEN .docx generation completes, THE DOCX_Exporter SHALL verify that the generated file exists on disk, has non-zero size, and is a valid Office Open XML package readable by python-docx before any download is initiated.
7. WHEN .docx generation completes successfully and the validity check passes, THE Architecture_Doc_Viewer SHALL initiate a browser download of the generated file using the filename pattern `architecture-YYYY-MM-DD.docx` where `YYYY-MM-DD` is the export date in the server's local time zone (ISO 8601).
8. IF .docx generation fails for any reason (including generation error, 30-second timeout, or invalid OOXML package), THEN THE DOCX_Exporter SHALL return an error response identifying the failure cause from the set {generation_error, timeout, invalid_package}, THE Architecture_Doc_Viewer SHALL NOT initiate a download, and THE Architecture_Doc_Viewer SHALL display a user-visible error indicator describing the failure cause and re-enable the Download Word Document button.
9. WHILE a .docx export request is being processed, THE Architecture_Doc_Viewer SHALL display the Download Word Document button as disabled with a visible progress indicator and SHALL reject duplicate concurrent export requests from the same session.
10. WHILE no .docx export request is being processed in the current session, THE Architecture_Doc_Viewer SHALL display the Download Word Document button as enabled with no error or progress indicator.

### Requirement 6: Persist Document Content Locally

**User Story:** As a document maintainer, I want my edits to persist between application restarts, so that I do not lose changes when the Local_Server is restarted.

#### Acceptance Criteria

1. THE Local_Server SHALL store the canonical Document_Content as a Markdown file within the Document_Store under the application's data directory at `app/data/`, where the Document_Content size SHALL be permitted to range from 0 bytes up to a maximum of 10,000,000 bytes.
2. WHEN the Local_Server starts and a stored Document_Content file exists in the Document_Store, THE Local_Server SHALL load that file's contents as the current Document_Content before the Architecture_Doc_Viewer is rendered for any request.
3. WHEN the Local_Server starts and no stored Document_Content file exists in the Document_Store, THE Local_Server SHALL initialize the current Document_Content to an empty document and SHALL render the Architecture_Doc_Viewer in the empty document state.
4. WHEN the user saves edits, THE Local_Server SHALL write the updated Document_Content to the Document_Store using an atomic file write such that any process interruption during the write leaves either the previous Document_Content or the fully updated Document_Content on disk and never a partially written file.
5. WHEN a save operation completes successfully, THE Local_Server SHALL update the single backup file in the Document_Store so the backup file contains the Document_Content that was current immediately before this save.
6. IF writing the updated Document_Content to the Document_Store fails during a save operation, THEN THE Local_Server SHALL return an error response to the caller indicating that the save failed, SHALL leave the previously persisted Document_Content unchanged, and SHALL leave the existing backup file unchanged.
7. IF reading the Document_Store at startup fails, THEN THE Local_Server SHALL render the Architecture_Doc_Viewer in the empty document state without aborting application startup, SHALL attempt to record the failure to the application log within 5 seconds of the failure being detected, and SHALL treat any failure of that log attempt as non-fatal so that startup completes regardless.

### Requirement 7: Round-Trip Fidelity Across View, Edit, and Export

**User Story:** As a document maintainer, I want the document content to remain equivalent across viewing, editing, and exporting, so that I can trust that exports match what I see and that editing does not silently drop content.

#### Acceptance Criteria

1. WHEN the user opens the Document_Editor and immediately saves without making any character-level edits, THE Local_Server SHALL persist Document_Content that satisfies Structural_Equivalence with the previously saved version as defined in the Glossary.
2. IF a no-op save produces persisted Document_Content that does not satisfy Structural_Equivalence with the previously saved version, THEN THE Local_Server SHALL return an error response identifying the structural element where divergence was first detected, SHALL leave the previously persisted Document_Content unchanged, and SHALL leave the existing backup file unchanged.
3. WHEN the user downloads the PDF and re-downloads the PDF within the same editing session without intervening edits, THE PDF_Exporter SHALL produce two PDFs whose Visible_Textual_Content as defined in the Glossary is identical.
4. WHEN the user downloads the Word Document and re-downloads the Word Document within the same editing session without intervening edits, THE DOCX_Exporter SHALL produce two .docx files whose Visible_Textual_Content as defined in the Glossary is identical.
5. IF text extraction from any successfully generated PDF or .docx export yields empty Visible_Textual_Content while the source Document_Content is non-empty, THEN THE corresponding exporter SHALL return an error response identifying the extraction failure and THE Architecture_Doc_Viewer SHALL NOT initiate a download.

### Requirement 8: Local-Only Access and Authentication

**User Story:** As an operator, I want the page to be reachable only locally and only by authenticated users of the rdr-dashboard, so that the document is not unintentionally exposed.

#### Acceptance Criteria

1. THE Local_Server SHALL serve the Architecture_Doc_Viewer only on the same host and port as the existing rdr-dashboard application.
2. WHERE the rdr-dashboard authentication system is enabled, THE Local_Server SHALL require the same authenticated session for all Architecture_Doc_Viewer routes including the view route, the edit save route, the PDF download route, and the DOCX download route.
3. IF a non-AJAX unauthenticated request reaches an Architecture_Doc_Viewer route while authentication is enabled, THEN THE Local_Server SHALL redirect the request to the rdr-dashboard login page and SHALL include the originally requested Architecture_Doc_Viewer URL as a return-URL parameter so the user is sent back to it after successful login.
4. IF an AJAX unauthenticated request reaches an Architecture_Doc_Viewer route while authentication is enabled, THEN THE Local_Server SHALL return an unauthorized error response (without redirecting) so the client can handle the auth state explicitly.
5. WHERE the rdr-dashboard authentication system is disabled, THE Local_Server SHALL serve all Architecture_Doc_Viewer routes without requiring authentication, while continuing to enforce the loopback-only binding from Requirement 1.

### Requirement 9: AWS Architecture Icons Palette

**User Story:** As a diagram author, I want a categorized palette of official AWS Architecture Icons, so that I can compose diagrams using only AWS-standard symbols.

#### Acceptance Criteria

1. THE Local_Server SHALL load the AWS_Icon_Palette only from the on-disk AWS icons location served as static assets by the Local_Server, and SHALL NOT issue any external network request to load icons.
2. THE AWS_Icon_Palette SHALL group every icon under the official AWS category to which it belongs (Compute, Storage, Database, Networking, Security, Management, Application Integration, Analytics, Containers, and the remaining official AWS categories), with each icon appearing in exactly one category.
3. THE AWS_Icon_Palette SHALL expose, for each icon, the official AWS service name as the icon's accessible label so the label is reachable by screen readers and by keyboard focus.
4. THE AWS_Icon_Palette SHALL contain only AWS_Standard_Symbol icons and SHALL NOT contain any icon that is not an AWS_Standard_Symbol.
5. IF an icon file referenced by the AWS_Icon_Palette manifest is missing or unreadable at palette load time, THEN THE Local_Server SHALL render that icon entry in the palette as a labeled placeholder identifying the missing icon by its official AWS service name, SHALL log the load failure with the icon's manifest path, and SHALL continue loading the remaining palette entries.
6. THE AWS_Icon_Palette SHALL be keyboard-navigable such that every icon entry is reachable using Tab and arrow-key navigation, can be activated with the Enter key and the Space key to place the icon onto the Diagram_Canvas at the canvas focus position, and exposes a visible focus indicator that complies with the Brand_Kit focus-visible style.
7. THE AWS_Icon_Palette SHALL support drag-and-drop placement onto the Diagram_Canvas and click-to-place placement onto the Diagram_Canvas, and both placement methods SHALL produce the same Visible_Diagram_Content for the same target position.

### Requirement 10: HLD Diagram Authoring

**User Story:** As an architect, I want to author the High-Level Design diagram on a canvas, so that I can communicate the system's services, regions, availability zones, and primary data flows.

#### Acceptance Criteria

1. WHEN the user drags an AWS_Standard_Symbol from the AWS_Icon_Palette onto the Diagram_Canvas in HLD authoring mode, THE Diagram_Canvas SHALL place that symbol at the drop position and SHALL include the symbol in the Visible_Diagram_Content of the HLD_Diagram.
2. WHEN the user creates a connector between two placed AWS_Standard_Symbol nodes on the Diagram_Canvas, THE Diagram_Canvas SHALL render the connector as a directed connector with an arrowhead following the AWS connector convention defined in Requirement 15, and SHALL include the connector and its source-to-target direction in the Visible_Diagram_Content of the HLD_Diagram.
3. THE Diagram_Canvas SHALL allow the user to attach a textual label to any placed AWS_Standard_Symbol and to any connector, and SHALL include the label text in the Visible_Diagram_Content of the HLD_Diagram.
4. THE Diagram_Canvas SHALL allow the user to enclose one or more placed AWS_Standard_Symbol nodes inside a labeled container that represents a Region, an Availability Zone, a VPC, or a Subnet, and SHALL include the container boundary, the container label, and the container type in the Visible_Diagram_Content of the HLD_Diagram.
5. THE Diagram_Canvas SHALL provide undo and redo controls that retain at minimum the last 20 reversible authoring steps in a single editing session, where every placement, connector creation, label edit, group creation, deletion, and move counts as one reversible step.
6. THE Diagram_Canvas SHALL provide pan and zoom controls operable by mouse and by keyboard, and SHALL provide a snap-to-grid mode that, while enabled, aligns each newly placed or moved AWS_Standard_Symbol to the nearest grid intersection.
7. WHEN the user activates Save on the HLD_Diagram, THE Local_Server SHALL persist the HLD_Diagram canonical file in the Diagram_Store such that, after a subsequent reload of the HLD_Diagram from that file, the resulting Visible_Diagram_Content is equal to the Visible_Diagram_Content that was on the Diagram_Canvas at the moment of save.
8. IF a save of the HLD_Diagram fails for any reason, THEN THE Local_Server SHALL return an error response identifying the failure cause, SHALL leave the previously persisted HLD_Diagram canonical file unchanged, SHALL leave the existing single backup file for the HLD_Diagram unchanged, and THE Diagram_Canvas SHALL remain in authoring mode with the user's unsaved Visible_Diagram_Content preserved.

### Requirement 11: LLD Diagram Authoring

**User Story:** As an architect, I want to author the Low-Level Design diagram on a canvas, so that I can specify protocols, ports, IAM principals, instance and runtime details, and fine-grained data flows.

#### Acceptance Criteria

1. THE Diagram_Canvas in LLD authoring mode SHALL provide every authoring primitive defined in Requirement 10 (drag-drop placement, directed connectors with AWS-convention arrowheads, symbol and connector labels, labeled containers, undo/redo of at least 20 steps, pan/zoom, snap-to-grid, and save semantics).
2. THE Diagram_Canvas in LLD authoring mode SHALL allow the user to attach a protocol-and-port annotation to any connector in the form `<PROTOCOL>:<PORT>` (for example, `HTTPS:443` or `TCP:5432`), and SHALL include the annotation text in the Visible_Diagram_Content of the LLD_Diagram.
3. THE Diagram_Canvas in LLD authoring mode SHALL allow the user to attach an IAM principal label to any placed AWS_Standard_Symbol, and SHALL include the IAM principal label in the Visible_Diagram_Content of the LLD_Diagram.
4. THE Diagram_Canvas in LLD authoring mode SHALL allow the user to attach an instance-or-runtime detail tag (for example, `t3.micro`, `python3.11`, or `db.r6g.large`) to any placed AWS_Standard_Symbol, and SHALL include the detail tag in the Visible_Diagram_Content of the LLD_Diagram.
5. THE AWS_Icon_Palette in LLD authoring mode SHALL expose every fine-grained AWS_Standard_Symbol variant present in the official AWS Architecture Icons set, including service sub-resource icons, with no fine-grained variant hidden or filtered out.
6. WHEN the user activates Save on the LLD_Diagram, THE Local_Server SHALL persist the LLD_Diagram canonical file in the Diagram_Store such that, after a subsequent reload of the LLD_Diagram from that file, the resulting Visible_Diagram_Content is equal to the Visible_Diagram_Content that was on the Diagram_Canvas at the moment of save.
7. IF a save of the LLD_Diagram fails for any reason, THEN THE Local_Server SHALL return an error response identifying the failure cause, SHALL leave the previously persisted LLD_Diagram canonical file unchanged, SHALL leave the existing single backup file for the LLD_Diagram unchanged, and THE Diagram_Canvas SHALL remain in authoring mode with the user's unsaved Visible_Diagram_Content preserved.

### Requirement 12: Diagram Persistence

**User Story:** As a diagram author, I want my diagrams to persist between application restarts, so that I do not lose work when the Local_Server restarts.

#### Acceptance Criteria

1. THE Local_Server SHALL store the canonical HLD_Diagram as a draw.io XML file at `app/data/architecture_diagrams/hld.drawio` and SHALL store the canonical LLD_Diagram as a draw.io XML file at `app/data/architecture_diagrams/lld.drawio`, where each diagram file's size SHALL be permitted to range from 0 bytes up to a maximum of 10,000,000 bytes.
2. WHEN the Local_Server starts and a stored canonical file exists for an HLD_Diagram or LLD_Diagram in the Diagram_Store, THE Local_Server SHALL load that file's contents as the current canonical form of that diagram before the Diagram_Canvas is rendered for any request.
3. WHEN the Local_Server starts and no stored canonical file exists for an HLD_Diagram or LLD_Diagram in the Diagram_Store, THE Local_Server SHALL initialize that diagram to an empty Visible_Diagram_Content and SHALL render the Diagram_Canvas in the empty diagram state.
4. WHEN the user saves a diagram, THE Local_Server SHALL write the updated canonical diagram bytes to the Diagram_Store using an atomic file write such that any process interruption during the write leaves either the previous canonical bytes or the fully updated canonical bytes on disk and never a partially written file.
5. WHEN a save operation completes successfully, THE Local_Server SHALL update the single backup file for the saved diagram in the Diagram_Store so the backup file contains the canonical bytes that were current immediately before this save.
6. IF the canonical bytes submitted on Save are zero bytes, exceed 10,000,000 bytes, or fail to parse as draw.io XML, THEN THE Local_Server SHALL reject the save with an error response identifying the validation failure from the set {empty, oversize, invalid_xml}, SHALL leave the previously persisted canonical file unchanged, and SHALL leave the existing backup file unchanged.
7. IF writing the updated canonical diagram bytes to the Diagram_Store fails during a save operation, THEN THE Local_Server SHALL return an error response identifying the failure cause, SHALL leave the previously persisted canonical file unchanged, and SHALL leave the existing backup file unchanged.
8. IF reading a diagram canonical file in the Diagram_Store at startup fails, THEN THE Local_Server SHALL render the Diagram_Canvas for that diagram in the empty diagram state without aborting application startup, SHALL attempt to record the failure to the application log within 5 seconds of the failure being detected, and SHALL treat any failure of that log attempt as non-fatal so that startup completes regardless.

### Requirement 13: Diagram PNG Export

**User Story:** As a stakeholder, I want to download a high-resolution PNG of each architecture diagram, so that I can embed it in slide decks and reports.

#### Acceptance Criteria

1. WHILE the HLD_Diagram is loaded on the Diagram_Canvas, THE Architecture_Doc_Viewer SHALL display a Download PNG button for the HLD_Diagram, and WHILE the LLD_Diagram is loaded on the Diagram_Canvas, THE Architecture_Doc_Viewer SHALL display a Download PNG button for the LLD_Diagram, with each button visible and enabled for activation by mouse click, keyboard Enter key, and keyboard Space key.
2. WHEN the user activates a Download PNG button, THE Image_Exporter SHALL begin generating a PNG file from the canonical form of the corresponding diagram and SHALL complete generation within 30 seconds.
3. THE Image_Exporter SHALL produce each PNG at a resolution of at least two times the device pixel ratio reported by the requesting browser and at a minimum of 1920 pixels on the longer edge of the rendered diagram bounding box.
4. THE Image_Exporter SHALL render each PNG with a background that is either fully transparent or set to the Brand_Kit page background color, selectable per export request, and SHALL apply no other background color.
5. WHEN PNG generation completes successfully, THE Architecture_Doc_Viewer SHALL initiate a browser download of the generated PNG using the filename pattern `architecture-hld-YYYY-MM-DD.png` for the HLD_Diagram and `architecture-lld-YYYY-MM-DD.png` for the LLD_Diagram, where `YYYY-MM-DD` is the export date in the server's local time zone.
6. WHILE PNG generation is in progress for a diagram, THE Architecture_Doc_Viewer SHALL display an in-progress indicator on that diagram's Download PNG button and SHALL disable that button to prevent concurrent generation requests for the same diagram.
7. IF PNG generation fails for any reason, including exceeding the 30-second timeout, THEN THE Image_Exporter SHALL return an error response identifying the failure cause, THE Architecture_Doc_Viewer SHALL NOT initiate a download, THE Architecture_Doc_Viewer SHALL display an error message to the user identifying the failed diagram and the failure cause, and THE Architecture_Doc_Viewer SHALL re-enable that diagram's Download PNG button so the user can retry.

### Requirement 14: Diagram SVG Export

**User Story:** As a stakeholder, I want to download an SVG of each architecture diagram, so that I can scale it without quality loss and edit it in vector tools.

#### Acceptance Criteria

1. WHILE the HLD_Diagram is loaded on the Diagram_Canvas, THE Architecture_Doc_Viewer SHALL display a Download SVG button for the HLD_Diagram, and WHILE the LLD_Diagram is loaded on the Diagram_Canvas, THE Architecture_Doc_Viewer SHALL display a Download SVG button for the LLD_Diagram, with each button visible and enabled for activation by mouse click, keyboard Enter key, and keyboard Space key.
2. WHEN the user activates a Download SVG button, THE Image_Exporter SHALL begin generating an SVG file from the canonical form of the corresponding diagram and SHALL complete generation within 30 seconds.
3. THE Image_Exporter SHALL produce each SVG file as a valid SVG 1.1 document that passes XML well-formedness validation and that conforms to the SVG 1.1 schema for the elements it uses.
4. THE Image_Exporter SHALL inline every AWS_Standard_Symbol referenced by the diagram into the generated SVG, and the generated SVG SHALL contain no external resource references via `href`, `xlink:href`, `<image>` URLs, or `@font-face` URLs that point outside the file.
5. THE Image_Exporter SHALL embed every font used in the generated SVG either by converting glyphs to vector paths or by inlining the font as a base64 data URI inside an `@font-face` block, so that the SVG renders with identical glyph shapes on a system that has none of the source fonts installed.
6. THE Image_Exporter SHALL apply Brand_Kit colors only to non-icon elements of the SVG, including page background, container strokes and fills, connector strokes, and label text, and SHALL leave every AWS_Standard_Symbol unmodified per Requirement 15.
7. WHEN SVG generation completes successfully, THE Architecture_Doc_Viewer SHALL initiate a browser download of the generated SVG using the filename pattern `architecture-hld-YYYY-MM-DD.svg` for the HLD_Diagram and `architecture-lld-YYYY-MM-DD.svg` for the LLD_Diagram, where `YYYY-MM-DD` is the export date in the server's local time zone.
8. IF SVG generation fails for any reason, including exceeding the 30-second timeout, schema validation failure, or unresolved external reference, THEN THE Image_Exporter SHALL return an error response identifying the failure cause from the set {generation_error, timeout, invalid_svg, external_reference}, THE Architecture_Doc_Viewer SHALL NOT initiate a download, THE Architecture_Doc_Viewer SHALL display an error message to the user identifying the failed diagram and the failure cause, and THE Architecture_Doc_Viewer SHALL re-enable that diagram's Download SVG button so the user can retry.

### Requirement 15: AWS Standard Symbol Compliance

**User Story:** As a brand and architecture reviewer, I want every diagram to use only official AWS Architecture symbols and AWS-standard connectors, so that diagrams are unambiguous and review-ready.

#### Acceptance Criteria

1. THE Diagram_Canvas SHALL classify a placed icon as an AWS_Standard_Symbol only when the icon's file content checksum matches an entry in the AWS_Icon_Palette manifest or when the icon's served path matches an AWS_Icon_Palette manifest path, and SHALL classify any other placed icon as a non-AWS_Standard_Symbol.
2. IF a save of an HLD_Diagram or LLD_Diagram is requested while the Diagram_Canvas contains any non-AWS_Standard_Symbol element, THEN THE Local_Server SHALL reject the save with an error response identifying the offending elements by canvas position and SHALL leave the previously persisted canonical file unchanged.
3. THE Diagram_Canvas SHALL render every connector with the AWS connector specification: line weight as defined by the AWS_Icon_Palette manifest, arrowhead shape as defined by the AWS_Icon_Palette manifest, and stroke color as defined by the AWS_Icon_Palette manifest, with zero deviation across line weight, arrowhead, and stroke color.
4. IF a save of an HLD_Diagram or LLD_Diagram is requested while any connector on the Diagram_Canvas deviates from the AWS connector specification on line weight, arrowhead shape, or stroke color, THEN THE Local_Server SHALL reject the save with an error response identifying each non-conforming connector and SHALL leave the previously persisted canonical file unchanged.
5. IF an AWS_Standard_Symbol on the Diagram_Canvas has been recolored, redrawn, scaled non-uniformly, or substituted with a different image relative to its AWS_Icon_Palette manifest entry, THEN THE Local_Server SHALL reject the save with an error response identifying each modified symbol and SHALL leave the previously persisted canonical file unchanged.
6. IF the AWS_Icon_Palette manifest is missing at Local_Server startup, THEN THE Local_Server SHALL refuse to register the diagram authoring routes, SHALL surface a startup error identifying the missing manifest by path, and SHALL continue serving the non-diagram routes of the rdr-dashboard.

### Requirement 16: Diagram Embedding in Document Exports

**User Story:** As a stakeholder, I want the latest HLD and LLD diagrams embedded in the PDF and DOCX exports, so that the Architecture Document is self-contained.

#### Acceptance Criteria

1. WHEN the PDF_Exporter runs and the Document_Content contains a `<!-- diagram:hld -->` placeholder comment, THE PDF_Exporter SHALL fetch the latest successfully generated PNG of the HLD_Diagram from the export cache derived from the Diagram_Store and SHALL embed that PNG in the generated PDF at full page width with the caption "High-Level Design" placed at the position of the placeholder.
2. WHEN the PDF_Exporter runs and the Document_Content contains a `<!-- diagram:lld -->` placeholder comment, THE PDF_Exporter SHALL fetch the latest successfully generated PNG of the LLD_Diagram from the export cache derived from the Diagram_Store and SHALL embed that PNG in the generated PDF at full page width with the caption "Low-Level Design" placed at the position of the placeholder.
3. WHEN the DOCX_Exporter runs and the Document_Content contains a `<!-- diagram:hld -->` placeholder comment, THE DOCX_Exporter SHALL fetch the latest successfully generated PNG of the HLD_Diagram from the export cache derived from the Diagram_Store and SHALL embed that PNG in the generated .docx at full page width with the caption "High-Level Design" placed at the position of the placeholder.
4. WHEN the DOCX_Exporter runs and the Document_Content contains a `<!-- diagram:lld -->` placeholder comment, THE DOCX_Exporter SHALL fetch the latest successfully generated PNG of the LLD_Diagram from the export cache derived from the Diagram_Store and SHALL embed that PNG in the generated .docx at full page width with the caption "Low-Level Design" placed at the position of the placeholder.
5. IF a `<!-- diagram:hld -->` placeholder is present in the Document_Content and the latest successfully generated PNG of the HLD_Diagram is missing from the export cache or fails PNG signature validation, THEN the running exporter SHALL fail the export with an error response identifying the HLD_Diagram as the missing or invalid diagram, and THE Architecture_Doc_Viewer SHALL NOT initiate a download.
6. IF a `<!-- diagram:lld -->` placeholder is present in the Document_Content and the latest successfully generated PNG of the LLD_Diagram is missing from the export cache or fails PNG signature validation, THEN the running exporter SHALL fail the export with an error response identifying the LLD_Diagram as the missing or invalid diagram, and THE Architecture_Doc_Viewer SHALL NOT initiate a download.
7. WHERE neither a `<!-- diagram:hld -->` nor a `<!-- diagram:lld -->` placeholder is present in the Document_Content, THE PDF_Exporter and the DOCX_Exporter SHALL produce their exports without embedding any diagram and SHALL NOT fail the export on the basis of missing diagram PNGs.
