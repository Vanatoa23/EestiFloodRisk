"""Read an .xlsx file without losing anything, or refuse it.

openpyxl loads and saves the workbook, but it silently drops or changes what it does not know.
Three steps guard against that, all of them on the XML itself:

1. Package accepts only the parts, elements and attributes listed here. It runs before openpyxl.
2. restore() puts back what openpyxl changed while loading, such as exact numbers and dates.
3. differs() compares every cell and setting of the saved file with the original file.
"""

import io
import re
import zipfile
import zlib
from itertools import islice, zip_longest
from math import isfinite
from posixpath import dirname, join, normpath, split
from xml.parsers import expat

from openpyxl.cell.cell import Cell, MergedCell
from openpyxl.styles.cell_style import StyleArray
from openpyxl.styles.differential import DifferentialStyle
from openpyxl.styles.numbers import BUILTIN_FORMATS
from openpyxl.utils import get_column_letter
from openpyxl.utils.datetime import from_ISO8601, to_excel
from openpyxl.utils.indexed_list import IndexedList
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.workbook.properties import CalcProperties
from openpyxl.worksheet.dimensions import ColumnDimension, RowDimension
from openpyxl.worksheet.formula import ArrayFormula
from openpyxl.worksheet.header_footer import HeaderFooterItem
from openpyxl.xml.functions import Element

MAX_MEMBERS = 1000
MAX_UNPACKED = 200_000_000
MAX_ROW, MAX_COLUMN = 1_048_576, 16_384
CHUNK = 1 << 16


class RefusalError(Exception):
    """Stop without a result. The code decides which fixed sentence the user sees."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# --- What is accepted. Element: (attributes, child elements). ---

_OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE = "http://schemas.openxmlformats.org/package/2006/relationships/metadata"
_SHEET_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml"
_NAMESPACES = {
    "http://schemas.openxmlformats.org/spreadsheetml/2006/main": "",
    "http://schemas.openxmlformats.org/package/2006/content-types": "",
    "http://schemas.openxmlformats.org/package/2006/relationships": "",
    _OFFICE: "r:",
    "http://www.w3.org/XML/1998/namespace": "xml:",
    "http://schemas.openxmlformats.org/markup-compatibility/2006": "mc:",
    "http://schemas.microsoft.com/office/spreadsheetml/2009/9/ac": "x14ac:",
    "http://schemas.microsoft.com/office/spreadsheetml/2010/11/ac": "x15ac:",
    "http://schemas.microsoft.com/office/spreadsheetml/2009/9/main": "x14:",
    "http://schemas.microsoft.com/office/spreadsheetml/2010/11/main": "x15:",
    "http://schemas.microsoft.com/office/spreadsheetml/2018/calcfeatures": "xcalcf:",
    "http://schemas.libreoffice.org/": "loext:",
}
_REVISION = re.compile(r"http://schemas\.microsoft\.com/office/spreadsheetml/20\d\d/revision\d*")
# Written by Excel on every save, without any content of the user. These marks are not kept.
_SAVE_MARKS = frozenset({"mc:Ignorable", "xr:uid", "x14ac:dyDescent", "x14ac:knownFonts"})
# Written by LibreOffice on every save. With these values they say nothing.
_NEUTRAL = {name: ("false", "0") for name in ("backupFile", "function", "vbProcedure")}
_NEUTRAL["showObjects"] = ("all",)
_ANY = None  # any attribute


def _table(text: str) -> dict:
    """One element a line: name | attributes | children. "*" stands for any attribute."""
    result = {}
    for line in text.strip().splitlines():
        names, attributes, children = (part.split() for part in line.split("|"))
        allowed = _ANY if attributes == ["*"] else frozenset(attributes)
        for name in names:
            result[name] = (allowed, frozenset(children))
    return result


_CONTENT_TYPES = _table("""
Types | | Default Override
Default | Extension ContentType |
Override | PartName ContentType |
""")
_RELATIONSHIPS = _table("""
Relationships | | Relationship
Relationship | Id Type Target TargetMode |
""")
_STRINGS = _table("""
sst | count uniqueCount | si
si | | t
t | xml:space |
""")
_WORKBOOK = _table("""
workbook | | fileVersion workbookPr workbookProtection bookViews sheets definedNames calcPr \
extLst mc:AlternateContent xr:revisionPtr
fileVersion | appName lastEdited lowestEdited rupBuild codeName |
workbookPr | date1904 codeName defaultThemeVersion filterPrivacy |
workbookProtection | workbookPassword workbookPasswordCharacterSet revisionsPassword \
revisionsPasswordCharacterSet lockStructure lockWindows lockRevision revisionsAlgorithmName \
revisionsHashValue revisionsSaltValue revisionsSpinCount workbookAlgorithmName \
workbookHashValue workbookSaltValue workbookSpinCount |
bookViews | | workbookView
workbookView | visibility minimized showHorizontalScroll showVerticalScroll showSheetTabs \
xWindow yWindow windowWidth windowHeight tabRatio firstSheet activeTab autoFilterDateGrouping |
sheets | | sheet
sheet | name sheetId state r:id |
definedNames | | definedName
definedName | name comment customMenu description help statusBar localSheetId hidden \
publishToServer workbookParameter xml:space |
calcPr | calcId calcMode fullCalcOnLoad refMode iterate iterateCount iterateDelta \
fullPrecision calcCompleted calcOnSave concurrentCalc concurrentManualCount forceFullCalc |
mc:AlternateContent | | mc:Choice
mc:Choice | Requires | x15ac:absPath
x15ac:absPath | url |
xr:revisionPtr | * |
extLst | | ext
ext | uri | x14:workbookPr x15:workbookPr xcalcf:calcFeatures loext:extCalcPr
x14:workbookPr | defaultImageDpi |
x15:workbookPr | chartTrackingRefBase |
xcalcf:calcFeatures | | xcalcf:feature
xcalcf:feature | name |
loext:extCalcPr | stringRefSyntax |
""")
_FONT = "b i strike condense extend outline shadow u vertAlign sz color name family charset scheme"
_COLOR = "auto indexed rgb theme tint"
_STYLES = _table(f"""
styleSheet | | numFmts fonts fills borders cellStyleXfs cellXfs cellStyles dxfs tableStyles \
colors extLst
numFmts | count | numFmt
numFmt | numFmtId formatCode |
fonts | count | font
font | | {_FONT}
b i strike condense extend outline shadow u vertAlign sz name family charset scheme | val |
color fgColor bgColor rgbColor | {_COLOR} |
fills | count | fill
fill | | patternFill gradientFill
patternFill | patternType | fgColor bgColor
gradientFill | type degree left right top bottom | stop
stop | position | color
borders | count | border
border | outline diagonalUp diagonalDown | \
left right top bottom diagonal vertical horizontal start end
left right top bottom diagonal vertical horizontal start end | style | color
cellStyleXfs cellXfs | count | xf
xf | numFmtId fontId fillId borderId xfId quotePrefix pivotButton applyNumberFormat applyFont \
applyFill applyBorder applyAlignment applyProtection | alignment protection
alignment | horizontal vertical textRotation wrapText shrinkToFit indent relativeIndent \
justifyLastLine readingOrder |
protection | locked hidden |
cellStyles | count | cellStyle
cellStyle | name xfId builtinId iLevel hidden customBuiltin |
dxfs | count | dxf
dxf | | font numFmt fill alignment border protection
tableStyles | count defaultTableStyle defaultPivotStyle | tableStyle
tableStyle | name pivot table count | tableStyleElement
tableStyleElement | type size dxfId |
colors | | indexedColors mruColors
indexedColors | | rgbColor
mruColors | | color
extLst | | ext
ext | uri | x14:slicerStyles x15:timelineStyles
x14:slicerStyles | defaultSlicerStyle |
x15:timelineStyles | defaultTimelineStyle |
""")
_FILTER = f"""
autoFilter | ref | filterColumn sortState
filterColumn | colId hiddenButton showButton | \
filters top10 customFilters dynamicFilter colorFilter iconFilter
filters | blank calendarType | filter dateGroupItem
filter | val |
dateGroupItem | year month day hour minute second dateTimeGrouping |
top10 | top percent val filterVal |
customFilters | and | customFilter
customFilter | val operator |
dynamicFilter | type val valIso maxVal maxValIso |
colorFilter | dxfId cellColor |
iconFilter | iconSet iconId |
sortState | columnSort caseSensitive sortMethod ref | sortCondition
sortCondition | descending sortBy ref customList dxfId iconSet iconId |
color tabColor | {_COLOR} |
"""
_TABLE = _table(f"""
{_FILTER.strip()}
table | id name displayName comment ref tableType headerRowCount insertRow insertRowShift \
totalsRowCount totalsRowShown published headerRowDxfId dataDxfId totalsRowDxfId \
headerRowBorderDxfId tableBorderDxfId totalsRowBorderDxfId headerRowCellStyle dataCellStyle \
totalsRowCellStyle | autoFilter sortState tableColumns tableStyleInfo
tableColumns | count | tableColumn
tableColumn | id uniqueName name totalsRowFunction totalsRowLabel headerRowDxfId dataDxfId \
totalsRowDxfId headerRowCellStyle dataCellStyle totalsRowCellStyle | \
calculatedColumnFormula totalsRowFormula
calculatedColumnFormula totalsRowFormula | array xml:space |
tableStyleInfo | name showFirstColumn showLastColumn showRowStripes showColumnStripes |
""")
_HEADERS = "oddHeader oddFooter evenHeader evenFooter firstHeader firstFooter"
_SHEET = _table(f"""
{_FILTER.strip()}
worksheet | | sheetPr dimension sheetViews sheetFormatPr cols sheetData sheetProtection \
autoFilter mergeCells conditionalFormatting dataValidations hyperlinks printOptions pageMargins \
pageSetup headerFooter rowBreaks colBreaks ignoredErrors tableParts
sheetPr | codeName enableFormatConditionsCalculation filterMode published syncHorizontal \
syncRef syncVertical transitionEvaluation transitionEntry | tabColor outlinePr pageSetUpPr
outlinePr | applyStyles summaryBelow summaryRight showOutlineSymbols |
pageSetUpPr | autoPageBreaks fitToPage |
dimension | ref |
sheetViews | | sheetView
sheetView | windowProtection showFormulas showGridLines showRowColHeaders showZeros rightToLeft \
tabSelected showRuler showOutlineSymbols defaultGridColor showWhiteSpace view topLeftCell \
colorId zoomScale zoomScaleNormal zoomScaleSheetLayoutView zoomScalePageLayoutView zoomToFit \
workbookViewId | pane selection
pane | xSplit ySplit topLeftCell activePane state |
selection | pane activeCell activeCellId sqref |
sheetFormatPr | baseColWidth defaultColWidth defaultRowHeight customHeight zeroHeight thickTop \
thickBottom outlineLevelRow outlineLevelCol |
cols | | col
col | min max width style hidden bestFit customWidth outlineLevel collapsed |
sheetData | | row
row | r spans s customFormat ht hidden customHeight outlineLevel collapsed thickTop thickBot | c
c | r s t | f v is
f | t ref si ca aca xml:space |
v t | xml:space |
is | | t
sheetProtection | selectLockedCells selectUnlockedCells algorithmName sheet objects insertRows \
insertHyperlinks autoFilter scenarios formatColumns deleteColumns insertColumns pivotTables \
deleteRows formatCells saltValue formatRows sort spinCount password hashValue |
mergeCells | count | mergeCell
mergeCell | ref |
conditionalFormatting | sqref | cfRule
cfRule | type rank priority equalAverage operator aboveAverage dxfId stdDev stopIfTrue \
timePeriod text percent bottom | colorScale dataBar iconSet formula
colorScale | | cfvo color
dataBar | minLength maxLength showValue | cfvo color
iconSet | iconSet showValue percent reverse | cfvo
cfvo | type val gte |
formula formula1 formula2 | xml:space |
dataValidations | disablePrompts xWindow yWindow count | dataValidation
dataValidation | sqref showDropDown showInputMessage showErrorMessage allowBlank errorTitle \
error promptTitle prompt type errorStyle imeMode operator | formula1 formula2
hyperlinks | | hyperlink
hyperlink | ref location tooltip display r:id |
printOptions | horizontalCentered verticalCentered headings gridLines gridLinesSet |
pageMargins | left right top bottom header footer |
pageSetup | orientation paperSize scale fitToHeight fitToWidth firstPageNumber \
useFirstPageNumber paperHeight paperWidth pageOrder usePrinterDefaults blackAndWhite draft \
cellComments errors horizontalDpi verticalDpi copies r:id |
headerFooter | differentOddEven differentFirst scaleWithDoc alignWithMargins | {_HEADERS}
{_HEADERS} | xml:space |
rowBreaks colBreaks | count manualBreakCount | brk
brk | id min max man pt |
ignoredErrors | | ignoredError
ignoredError | * |
tableParts | count | tablePart
tablePart | r:id |
""")
_TEXT = frozenset(
    "v f t formula formula1 formula2 definedName calculatedColumnFormula totalsRowFormula".split()
    + _HEADERS.split()
)
# Relationship type: (kind, content type, the only path that openpyxl reads, or None).
_LINKS = {
    "": {
        f"{_OFFICE}/officeDocument": ("workbook", f"{_SHEET_TYPE}.sheet.main+xml", None),
        f"{_OFFICE}/extended-properties": (
            "app",
            "application/vnd.openxmlformats-officedocument.extended-properties+xml",
            "docProps/app.xml",
        ),
        f"{_PACKAGE}/core-properties": (
            "core",
            "application/vnd.openxmlformats-package.core-properties+xml",
            "docProps/core.xml",
        ),
        f"{_PACKAGE}/thumbnail": ("thumbnail", "image/", None),
    },
    "workbook": {
        f"{_OFFICE}/worksheet": ("worksheet", f"{_SHEET_TYPE}.worksheet+xml", None),
        f"{_OFFICE}/styles": ("styles", f"{_SHEET_TYPE}.styles+xml", "xl/styles.xml"),
        f"{_OFFICE}/theme": (
            "theme",
            "application/vnd.openxmlformats-officedocument.theme+xml",
            "xl/theme/theme1.xml",
        ),
        f"{_OFFICE}/sharedStrings": ("strings", f"{_SHEET_TYPE}.sharedStrings+xml", None),
        f"{_OFFICE}/calcChain": ("calcChain", f"{_SHEET_TYPE}.calcChain+xml", None),
    },
    "worksheet": {
        f"{_OFFICE}/table": ("table", f"{_SHEET_TYPE}.table+xml", None),
        f"{_OFFICE}/printerSettings": ("printer", f"{_SHEET_TYPE}.printerSettings", None),
    },
}
_HYPERLINK = f"{_OFFICE}/hyperlink"
_SHEET_NAME = re.compile(r"[^\\*?:/\[\]\x00-\x1f]{1,31}")


# --- XML. A node is [name, attributes, text, children]. ---


def _short(name: str) -> str:
    """ "namespace name" as expat gives it -> "prefix:name", or a name that no table holds."""
    space, _, local = name.rpartition(" ")
    if not space:
        return f"?{local}"
    if _REVISION.fullmatch(space):
        return f"xr:{local}"
    prefix = _NAMESPACES.get(space)
    return f"?{name}" if prefix is None else prefix + local


_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main "
_KNOWN = {_MAIN + name: name for name in _SHEET}


def _wrong_format(*_):
    raise RefusalError("INPUT_FORMAT")


def _check_encoding(_version, encoding, _standalone):
    if encoding is not None and encoding.lower() != "utf-8":
        raise RefusalError("INPUT_FORMAT")


def _parser():
    parser = expat.ParserCreate("utf-8", namespace_separator=" ")
    parser.buffer_text = True
    parser.XmlDeclHandler = _check_encoding
    parser.StartDoctypeDeclHandler = parser.EntityDeclHandler = _wrong_format
    return parser


class _Reader:
    """Builds the tree of one part, and notes anything that its table does not list."""

    def __init__(self, table: dict, root: str, stream: str = ""):
        self.table, self.expected, self.stream = table, root, stream
        self.root, self.feature = None, False
        self.ready = []  # finished elements with the name in stream; they do not join the tree
        self._stack, self._skip = [], 0
        self._parser = parser = _parser()
        parser.StartElementHandler = self._start
        parser.EndElementHandler = self._end
        parser.CharacterDataHandler = self._text

    def feed(self, data: bytes, last: bool = False) -> None:
        self._parser.Parse(data, last)

    def _start(self, name, attributes):
        if self._skip:
            self._skip += 1
            return
        name = _KNOWN.get(name) or _short(name)
        stack = self._stack
        known = name in self.table[stack[-1][0]][1] if stack else name == self.expected
        if not known:
            self.feature = True
            self._skip = 1
            return
        if attributes:
            allowed = self.table[name][0]
            if allowed is not _ANY and not allowed.issuperset(attributes):
                attributes = {_short(k) if " " in k else k: v for k, v in attributes.items()}
                attributes = {k: v for k, v in attributes.items() if v not in _NEUTRAL.get(k, ())}
                if not allowed.issuperset(attributes.keys() - _SAVE_MARKS):
                    self.feature = True
        node = [name, attributes, "", []]
        if not stack:
            self.root = node
        elif name != self.stream:
            stack[-1][3].append(node)
        stack.append(node)

    def _end(self, _name):
        if self._skip:
            self._skip -= 1
            return
        node = self._stack.pop()
        if node[0] == self.stream:
            self.ready.append(node)

    def _text(self, data):
        if not self._skip and self._stack[-1][0] in _TEXT:
            self._stack[-1][2] += data


# --- The package ---


def _open(data: bytes) -> zipfile.ZipFile:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError, OSError, NotImplementedError):
        raise RefusalError("INPUT_FORMAT") from None
    names = set()
    for info in archive.infolist():
        name = info.orig_filename
        steps = name.removesuffix("/").split("/")
        if (
            info.flag_bits & 0x41  # encrypted, also the strong kind
            or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            or name.casefold() in names
            or any(step in ("", ".", "..") for step in steps)
            or re.search(r"[\\:\x00-\x1f\x7f]", name)
        ):
            raise RefusalError("INPUT_FORMAT")
        names.add(name.casefold())
    return archive


def _unpack_all(archive: zipfile.ZipFile) -> None:
    """Unpack once, to count the real size and to find damage. Nothing is kept."""
    total = 0
    try:
        for info in archive.infolist():
            with archive.open(info) as member:
                while chunk := member.read(CHUNK):
                    total += len(chunk)
                    if total > MAX_UNPACKED:
                        raise RefusalError("INPUT_LIMIT")
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError, ValueError, RuntimeError):
        raise RefusalError("INPUT_FORMAT") from None
    if len(archive.infolist()) > MAX_MEMBERS:
        raise RefusalError("INPUT_LIMIT")


def _whole(text: str | None, limit: int) -> int:
    """A whole number from 0 to limit - 1."""
    if text is None or not text.isascii() or not text.isdigit() or len(text) > 9:
        raise RefusalError("INPUT_FORMAT")
    if int(text) >= limit:
        raise RefusalError("INPUT_FORMAT")
    return int(text)


_COLUMNS = {get_column_letter(n): n for n in range(1, MAX_COLUMN + 1)}
_CELL = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})")
_NUMBER = re.compile(r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def position(text: str | None) -> tuple[int, int]:
    match = _CELL.fullmatch(text or "")
    column = match and _COLUMNS.get(match[1])
    if not column or int(match[2]) > MAX_ROW:
        raise RefusalError("INPUT_FORMAT")
    return int(match[2]), column


def area(text: str | None) -> tuple[int, int, int, int]:
    """First row, first column, last row and last column of a range such as A1:B2."""
    first, _, last = (text or "").partition(":")
    top, left = position(first)
    bottom, right = position(last) if last else (top, left)
    if bottom < top or right < left:
        raise RefusalError("INPUT_FORMAT")
    return top, left, bottom, right


class Sheet:
    """One worksheet. The lower fields are filled while its rows are read."""

    def __init__(self, name: str, state: str, part: str, links: dict, tables: dict):
        self.name, self.state, self.part, self.links, self.tables = name, state, part, links, tables
        self.root = None
        self.merged, self.arrays = [], []
        self.last_row = self.last_column = self.last_content = 0

    def parts(self, name: str) -> list:
        """The elements with this name directly under the worksheet."""
        return [node for node in self.root[3] if node[0] == name]


class Package:
    """An .xlsx file as its parts. Creating one makes checks 3 to 6 of amendment A2, section 7."""

    def __init__(self, data: bytes, limited: bool = True):
        self._archive = _open(data)
        if limited:
            _unpack_all(self._archive)
        self._feature = False
        entries = self._archive.infolist()
        self._names = {i.filename for i in entries if i.file_size or not i.is_dir()}
        self._read_types()
        self.kinds = {}  # part: kind
        self.strings, self.sheets, self.tree = [], [], None
        self.properties = {}
        self.formats, self.formatting, self.style_moves = ["General"], [], {}
        self.formulas = self.long_numbers = self.row_references = self.ignored_errors = False
        self._walk()
        self._read_rest()
        if limited:
            for sheet in self.sheets:
                self._measure(sheet)
            if self._feature:
                raise RefusalError("INPUT_FEATURE")

    @property
    def helper_parts(self) -> bool:
        dropped = {"calcChain", "printer", "thumbnail"}
        return self.ignored_errors or not dropped.isdisjoint(self.kinds.values())

    @property
    def unknown(self) -> bool:
        """Whether anything outside the lists was seen so far."""
        return self._feature

    # Parts

    def _chunks(self, part: str):
        try:
            with self._archive.open(part) as member:
                while chunk := member.read(CHUNK):
                    yield chunk
        except KeyError:
            raise RefusalError("INPUT_FORMAT") from None

    def _tree(self, part: str, table: dict, root: str) -> list:
        reader = _Reader(table, root)
        try:
            for chunk in self._chunks(part):
                reader.feed(chunk)
            reader.feed(b"", True)
        except expat.ExpatError:
            raise RefusalError("INPUT_FORMAT") from None
        self._feature |= reader.feature
        return reader.root or [root, {}, "", []]

    def _read_types(self) -> None:
        self._defaults, self._overrides = {}, {}
        if "[Content_Types].xml" not in self._names:
            raise RefusalError("INPUT_FORMAT")
        for name, attributes, _, _ in self._tree("[Content_Types].xml", _CONTENT_TYPES, "Types")[3]:
            target, key = (
                (self._defaults, attributes.get("Extension", "").lower())
                if name == "Default"
                else (self._overrides, attributes.get("PartName", "").removeprefix("/"))
            )
            if key in target or "ContentType" not in attributes:
                raise RefusalError("INPUT_FORMAT")
            target[key] = attributes["ContentType"]

    def _type(self, part: str) -> str:
        return self._overrides.get(part) or self._defaults.get(part.rpartition(".")[2].lower(), "")

    def _links_of(self, part: str) -> dict:
        """The relationships of a part: id -> (type, target, external)."""
        folder, name = split(part)
        path = join(folder, "_rels", f"{name}.rels")
        if path not in self._names:
            return {}
        self.kinds[path] = "relationships"
        links = {}
        for _, attributes, _, _ in self._tree(path, _RELATIONSHIPS, "Relationships")[3]:
            key, target = attributes.get("Id"), attributes.get("Target")
            if not key or key in links or target is None or "Type" not in attributes:
                raise RefusalError("INPUT_FORMAT")
            external = attributes.get("TargetMode", "Internal") == "External"
            if not external:
                target = target if target.startswith("/") else join("/", dirname(part), target)
                target = normpath(target).lstrip("/")
            links[key] = (attributes["Type"], target, external)
        return links

    def _follow(self, part: str, kind: str) -> dict:
        """Accept the listed kinds of linked parts. Return the links by id."""
        links = self._links_of(part)
        single = set()
        for relation, target, external in links.values():
            if kind == "worksheet" and relation == _HYPERLINK and external:
                continue
            found, content_type, path = _LINKS.get(kind, {}).get(relation, ("", "", None))
            if not found or external:
                self._feature = True
                continue
            if target not in self._names:
                raise RefusalError("INPUT_FORMAT")
            actual = self._type(target)
            if found == "workbook" and not actual.startswith((_SHEET_TYPE, "application/vnd.ms-")):
                raise RefusalError("INPUT_FORMAT")  # another kind of document
            matches = (
                actual.startswith("image/") if found == "thumbnail" else actual == content_type
            )
            if not matches or path not in (None, target):
                self._feature = True
                continue
            if target in self.kinds or (found in single and found not in ("worksheet", "table")):
                raise RefusalError("INPUT_FORMAT")
            single.add(found)
            self.kinds[target] = found
        return links

    def _part(self, kind: str) -> str | None:
        return next((part for part, found in self.kinds.items() if found == kind), None)

    def _walk(self) -> None:
        self.kinds["[Content_Types].xml"] = "types"
        root = self._follow("", "")
        part = self._part("workbook")
        if part is None:
            if any(relation == f"{_OFFICE}/officeDocument" for relation, _, _ in root.values()):
                return  # a macro workbook or template; already noted as a feature
            raise RefusalError("INPUT_FORMAT")
        links = self._follow(part, "workbook")
        self.tree = self._tree(part, _WORKBOOK, "workbook")
        self._read_styles()
        self._read_strings()
        for entry in self.book_parts("sheets", "sheet"):
            relation, target, external = links.get(entry[1].get("r:id"), ("", "", True))
            if external or not relation.startswith(_OFFICE):
                raise RefusalError("INPUT_FORMAT")
            if self.kinds.get(target) != "worksheet":
                self._feature = True  # a chart sheet, for instance
                continue
            self._add_sheet(entry[1], target)
        used = [sheet.part for sheet in self.sheets]
        names = {sheet.name.casefold() for sheet in self.sheets}
        if len(set(used)) != len(used) or len(names) != len(used):
            raise RefusalError("INPUT_FORMAT")
        if any(kind == "worksheet" and p not in used for p, kind in self.kinds.items()):
            self._feature = True
        if not self._feature and all(sheet.state != "visible" for sheet in self.sheets):
            raise RefusalError("INPUT_FORMAT")
        self._read_names()

    def book_parts(self, name: str, child: str) -> list:
        """The elements called child in the elements called name, directly under the workbook."""
        return [e for n in self.tree[3] if n[0] == name for e in n[3] if e[0] == child]

    def _add_sheet(self, attributes: dict, part: str) -> None:
        name, state = attributes.get("name", ""), attributes.get("state", "visible")
        if not _SHEET_NAME.fullmatch(name) or state not in ("visible", "hidden", "veryHidden"):
            raise RefusalError("INPUT_FORMAT")
        links = self._follow(part, "worksheet")
        tables = {}
        for key, (_, target, _) in links.items():
            if self.kinds.get(target) == "table":
                table = self._tree(target, _TABLE, "table")
                if table[1].get("tableType", "worksheet") != "worksheet":
                    self._feature = True
                tables[key] = table
        self.sheets.append(Sheet(name, state, part, links, tables))

    def _read_names(self) -> None:
        self.names = {}  # (name, sheet number or None): node
        for node in self.book_parts("definedNames", "definedName"):
            name, scope = node[1].get("name"), node[1].get("localSheetId")
            if scope is not None:
                scope = _whole(scope, max(len(self.sheets), 1))
            if not name or (name.casefold(), scope) in self.names:
                raise RefusalError("INPUT_FORMAT")
            self.names[name.casefold(), scope] = node
            if not name.startswith("_xlnm.") and refers_to_rows(node[2]):
                self.row_references = True

    def _read_styles(self) -> None:
        part = self._part("styles")
        if part is None:
            return
        groups = {node[0]: node[3] for node in self._tree(part, _STYLES, "styleSheet")[3]}
        custom = {
            _whole(node[1].get("numFmtId"), 1 << 29): node[1].get("formatCode", "")
            for node in groups.get("numFmts", ())
        }
        codes = []
        for node in groups.get("cellXfs", ()):
            number = _whole(node[1].get("numFmtId", "0"), 1 << 29)
            codes.append(custom.get(number) or BUILTIN_FORMATS.get(number) or f"#{number}")
        self.formats = codes or ["General"]
        self.formatting = groups.get("dxfs", [])
        # Where openpyxl moves the named style of each cell format: old number -> new number.
        kept, names = [], set()
        styles = [n[1] for n in groups.get("cellStyles", ())]
        for style in sorted(styles, key=lambda s: _whole(s.get("xfId"), 1 << 29)):
            number = int(style["xfId"])
            if number not in kept and style.get("name") not in names:
                kept.append(number)
                names.add(style.get("name"))
        self.style_moves = {old: new for new, old in enumerate(kept)}

    def _read_strings(self) -> None:
        part = self._part("strings")
        if part is None:
            return
        reader = _Reader(_STRINGS, "sst", stream="si")
        try:
            for chunk in self._chunks(part):
                reader.feed(chunk)
                self.strings += ["".join(t[2] for t in node[3]) for node in reader.ready]
                reader.ready.clear()
            reader.feed(b"", True)
        except expat.ExpatError:
            raise RefusalError("INPUT_FORMAT") from None
        self._feature |= reader.feature

    def _read_rest(self) -> None:
        """Every other XML part must at least be well formed. A part without a link is unknown."""
        for part in sorted(self._names):
            kind = self.kinds.get(part)
            if kind is None:
                self._feature = True
            xml = part.lower().endswith((".xml", ".rels", ".vml"))
            xml |= self._type(part).endswith(("+xml", "/xml"))
            if xml and kind in (None, "app", "core", "theme", "calcChain"):
                parser = _parser()
                if kind in ("app", "core"):
                    self._note_properties(parser)
                try:
                    for chunk in self._chunks(part):
                        parser.Parse(chunk, False)
                    parser.Parse(b"", True)
                except expat.ExpatError:
                    raise RefusalError("INPUT_FORMAT") from None

        self._feature |= bool(self.properties.get("HyperlinkBase"))  # openpyxl would drop it

    def _note_properties(self, parser) -> None:
        """Keep the texts of the document properties, such as the title, by their local names."""
        path = []

        def text(data):
            if len(path) > 1:
                self.properties[path[1]] = self.properties.get(path[1], "") + data

        parser.StartElementHandler = lambda name, _: path.append(name.rpartition(" ")[2])
        parser.EndElementHandler = lambda _: path.pop()
        parser.CharacterDataHandler = text

    # Rows

    def rows(self, sheet: Sheet):
        """Yield (row number, attributes, cells), a cell being (column, style, kind, value).

        Kinds: n number (as written), s text, b boolean, e error, d ISO date, f formula,
        F dependent of a shared formula (its SharedFormula, formula, or None if it cannot be moved),
        a array formula (range, formula), and None for a cell without content.
        """
        reader = _Reader(_SHEET, "worksheet", stream="row")
        sheet.merged, sheet.arrays, shared, last = [], [], {}, 0
        try:
            for chunk in self._chunks(sheet.part):
                reader.feed(chunk)
                for node in reader.ready:
                    row = self._row(node, last, shared, sheet)
                    last = row[0]
                    yield row
                reader.ready.clear()
            reader.feed(b"", True)
        except expat.ExpatError:
            raise RefusalError("INPUT_FORMAT") from None
        self._feature |= reader.feature
        sheet.root = reader.root or ["worksheet", {}, "", []]
        sheet.merged = [
            area(cell[1].get("ref")) for node in sheet.parts("mergeCells") for cell in node[3]
        ]

    def _row(self, node: list, last: int, shared: dict, sheet: Sheet) -> tuple:
        attributes = node[1]
        number = attributes.get("r")
        index = last + 1 if number is None else _whole(number, MAX_ROW + 1)
        if index <= last or index > MAX_ROW:
            raise RefusalError("INPUT_FORMAT")
        if "s" in attributes:
            _whole(attributes["s"], len(self.formats))
        cells, column, styles = [], 0, len(self.formats)
        for _, a, _, children in node[3]:
            place = a.get("r")
            if place is None:
                column += 1
                if column > MAX_COLUMN:
                    raise RefusalError("INPUT_FORMAT")
            else:
                match = _CELL.fullmatch(place)
                found = _COLUMNS.get(match[1], 0) if match else 0
                if found <= column or int(match[2]) != index:
                    raise RefusalError("INPUT_FORMAT")
                column = found
            style = a.get("s")
            style = 0 if style is None else _whole(style, styles)
            kind = value = None
            if children:
                kind, value = self._content(
                    a.get("t", "n"), children, (index, column), shared, sheet
                )
            cells.append((column, style, kind, value))
        return index, attributes, cells

    def _content(self, kind: str, children: list, place, shared: dict, sheet: Sheet) -> tuple:
        parts = {child[0]: child for child in children}
        if len(parts) != len(children):
            raise RefusalError("INPUT_FORMAT")
        if "f" in parts:
            return self._formula(parts["f"], place, shared, sheet)
        if kind == "inlineStr":
            return ("s", "".join(t[2] for t in parts["is"][3])) if "is" in parts else (None, None)
        if "v" not in parts:
            return None, None
        text = parts["v"][2]
        if kind == "str":
            return "s", text
        text = text.strip()
        if not text:
            return None, None
        if kind == "n":
            if not _NUMBER.fullmatch(text) or not isfinite(float(text)):
                raise RefusalError("INPUT_FORMAT")
            return "n", text
        if kind == "s":
            return "s", self.strings[_whole(text, len(self.strings))]
        if kind == "b" and text in ("0", "1"):
            return "b", text
        if kind == "e":
            return "e", text
        if kind == "d":
            try:
                to_excel(from_ISO8601(text))
            except (ValueError, TypeError, AttributeError):
                raise RefusalError("INPUT_FORMAT") from None
            return "d", text
        raise RefusalError("INPUT_FORMAT")

    def _formula(self, node: list, place, shared: dict, sheet: Sheet) -> tuple:
        kind, text = node[1].get("t", "normal"), node[2]
        if kind == "array":
            sheet.arrays.append(area(node[1].get("ref")))
            return "a", (node[1]["ref"], text)
        if kind == "shared":
            key = node[1].get("si")
            if key in shared and not text:
                moved = shared[key].at(*place)
                self._feature |= moved is None
                return "F", (shared[key], moved)
            if key is None or key in shared or not text:
                raise RefusalError("INPUT_FORMAT")
            shared[key] = SharedFormula(text, place, area(node[1].get("ref")))
        elif kind != "normal":  # a data table
            self._feature = True
        return "f", text

    def _measure(self, sheet: Sheet) -> None:
        """Read a sheet once: its used area, its last content and what needs a warning."""
        for index, _, cells in self.rows(sheet):
            if not cells:
                continue
            sheet.last_row = index
            sheet.last_column = max(sheet.last_column, cells[-1][0])
            for _, _, kind, value in cells:
                if kind is None or (kind == "s" and not value):
                    continue
                sheet.last_content = index
                if kind == "n":
                    if len(value) > 17 and _digits(value) > 17:
                        self.long_numbers = True
                elif kind in ("f", "a", "F"):
                    self.formulas = True
                    text = value[1] if kind == "a" else value
                    if kind != "F" and ":" in text and refers_to_rows(text):
                        self.row_references = True
        self.ignored_errors |= bool(sheet.parts("ignoredErrors"))
        areas = list(sheet.merged)
        for node in sheet.parts("hyperlinks"):
            for link in node[3]:
                areas.append(area(link[1].get("ref")))
                key = link[1].get("r:id")
                if key is not None and sheet.links.get(key, ("",))[0] != _HYPERLINK:
                    raise RefusalError("INPUT_FORMAT")
        shown = [part[1].get("r:id") for node in sheet.parts("tableParts") for part in node[3]]
        if any(key not in sheet.tables for key in shown) or len(set(shown)) != len(shown):
            raise RefusalError("INPUT_FORMAT")
        if len(shown) != len(sheet.tables):
            self._feature = True
        areas += [area(table[1].get("ref")) for table in sheet.tables.values()]
        for _, _, bottom, right in areas:
            sheet.last_row = max(sheet.last_row, bottom)
            sheet.last_column = max(sheet.last_column, right)
        # Merged ranges may not overlap. openpyxl would need endless time for many large ones.
        covered = sum((b - t + 1) * (r - lf + 1) for t, lf, b, r in sheet.merged)
        if covered > sheet.last_row * sheet.last_column:
            raise RefusalError("INPUT_FORMAT")
        trees = [n for n in sheet.root[3] if n[0] in ("conditionalFormatting", "dataValidations")]
        trees += sheet.tables.values()
        if any(refers_to_rows(text) for tree in trees for text in _texts(tree)):
            self.row_references = True


def _texts(node: list):
    if node[2]:
        yield node[2]
    for child in node[3]:
        yield from _texts(child)


def _digits(number: str) -> int:
    return len(re.split("[eE]", number)[0].lstrip("+-").replace(".", "").lstrip("0"))


_NOT_REFERENCES = re.compile(r'"(?:[^"]|"")*"|\'(?:[^\']|\'\')*\'|\[[^\[\]]*\]')
_WHOLE_ROWS = re.compile(r"(?<![\w.$:])\$?[0-9]+\s*:\s*\$?[0-9]+(?![\w.:])")


def refers_to_rows(formula: str) -> bool:
    """Whether a formula holds a reference to whole rows, such as 2:2 or $1:$3."""
    return ":" in formula and bool(_WHOLE_ROWS.search(_NOT_REFERENCES.sub("''", formula)))


# --- Shared formulas. The file holds only the first one; the others are the same, but moved. ---

_PIECES = re.compile(
    r"""(?P<text>"(?:[^"]|"")*")
    |(?P<sheet>'(?:[^']|'')+'!)
    |(?P<error>\#(?:REF!|N/A|DIV/0!|NAME\?|NULL!|NUM!|VALUE!|SPILL!|CALC!))(?![\w$'])
    |(?P<lines>\$?[A-Za-z]{1,3}:\$?[A-Za-z]{1,3}|\$?[0-9]{1,7}:\$?[0-9]{1,7})(?![\w.$\\?!(])
    |(?P<number>(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)(?![\w.$\\?!(])
    |(?P<word>[\w.$\\?]+)
    |(?P<operator>[-+*/^&=<>%(),;{}:\s])""",
    re.VERBOSE,
)
_REFERENCE = re.compile(r"(\$?)([A-Za-z]{1,3})(\$?)([0-9]+)", re.ASCII)
_LINE = re.compile(r"(\$?)([A-Za-z]*)([0-9]*)", re.ASCII)
_PLAIN_NAME = re.compile(r"[^\W\d][\w.]*")
_SHEET_RANGE = re.compile(r":[^\W\d][\w.]*!")


class SharedFormula:
    """The first formula of a group, cut into fixed texts and references.

    A formula with anything that is not known here for certain is not moved, but refused.
    """

    def __init__(self, text: str, place: tuple, cells: tuple):
        self.text, self.place, self._cells = text, place, cells
        self._parts = _cut(text)

    def at(self, row: int, column: int) -> str | None:
        """The formula of another cell of the group, or None if that is not certain."""
        top, left, bottom, right = self._cells
        if self._parts is None or not (top <= row <= bottom and left <= column <= right):
            return None
        down, across = row - self.place[0], column - self.place[1]
        result, before = [], None
        for part in self._parts:
            if type(part) is str:
                result.append(part)
                continue
            row, column, joined = part
            text, corner = "", []
            for fixed, number, step, limit in (
                (*column, across, MAX_COLUMN),
                (*row, down, MAX_ROW),
            ):
                if number:
                    number += 0 if fixed else step
                    if not 1 <= number <= limit:
                        return None  # past the edge of the sheet
                    text += fixed + (
                        get_column_letter(number) if limit == MAX_COLUMN else str(number)
                    )
                corner.append(number)
            if joined and (corner[0] < before[0] or corner[1] < before[1]):
                return None  # the corners changed places, and Excel would show them in order
            before = corner
            result.append(text)
        return "".join(result)


def _cut(text: str) -> list | None:
    """Fixed texts, and references as ((row fixed, row), (column fixed, column), joined).

    A row or column that a reference does not name is 0. Joined means that this reference and
    the one before it are the corners of one range. None: not everything is understood.
    """
    parts, end = [], 0
    kinds, colon = [], False  # kinds of the pieces so far; whether the last one was a colon
    for match in _PIECES.finditer(text):
        kind, piece, start = match.lastgroup, match[0], end
        if match.start() != start:
            return None
        end = match.end()
        after = text[end : end + 1]
        previous = kinds[-1] if kinds else ""
        if previous == "sheet" and kind not in ("word", "lines", "error"):
            return None
        rest = text[end:].lstrip() if kind in ("word", "number") else ""
        ranged = colon or rest.startswith(":")
        if kind == "number" and ranged:
            return None
        if kind == "lines":
            pair = []
            for line in piece.split(":"):
                fixed, letters, digits = _LINE.fullmatch(line).groups()
                column = _COLUMNS.get(letters.upper(), 0)
                row = int(digits or 0)
                if not column and not 1 <= row <= MAX_ROW:
                    return None
                pair.append(((fixed, row), (fixed, column)))
            parts += [(*pair[0], False), ":", (*pair[1], True)]
        elif kind == "word":
            found = _REFERENCE.fullmatch(piece)
            if after == "!":
                if found or previous == "sheet" or not _PLAIN_NAME.fullmatch(piece):
                    return None  # Excel puts such a sheet name between quotes
                kind = "sheetname"
                parts.append(piece)
            elif after == "(":
                if previous == "sheet" or not _PLAIN_NAME.fullmatch(piece):
                    return None
                parts.append(piece)
            elif found:
                column, row = _COLUMNS.get(found[2].upper(), 0), int(found[4][:8])
                if not column or found[4][0] == "0" or row > MAX_ROW or rest.startswith("("):
                    return None
                joined = kinds[-2:] == ["reference", ":"] and text[start - 1] == ":"
                parts.append(((found[3], row), (found[1], column), joined))
                kind = "reference"
            elif "$" in piece or piece[0].isdigit() or piece[0] == ".":
                return None
            else:
                if ranged and piece.upper() in _COLUMNS and not _SHEET_RANGE.match(text, end):
                    return None
                parts.append(piece)
        else:
            parts.append(piece)
        if kind == "operator" and piece.isspace():
            continue
        colon = piece == ":"
        kinds.append(":" if colon else kind)
        if kind == "sheetname":
            parts.append("!")
            end += 1
            kinds[-1] = "sheet"
    return parts if end == len(text) and kinds[-1:] != ["sheet"] else None


_MOVABLE = re.compile(
    r"""("(?:[^"]|"")*"|'(?:[^']|'')*')
    |(?<![\w.$\\?])(?:(\$?)([A-Z]{1,3})(\$?)([0-9]{1,7})|(\$?)([A-Z]{1,3}):(\$?)([A-Z]{1,3})
    |(\$?)([0-9]{1,7}):(\$?)([0-9]{1,7}))(?![\w.$\\?!(])""",
    re.VERBOSE | re.IGNORECASE,
)


def relative(formula: str, place: tuple) -> str:
    """A formula with distances in place of references. It is equal in all cells of a group.

    This does not use SharedFormula, so that the check of the output can find its mistakes.
    """

    def distance(match):
        if match[1]:
            return match[1]
        result = []
        for fixed, name in zip(match.groups()[1::2], match.groups()[2::2], strict=True):
            if name is not None:
                letters = name.isalpha()
                number = _COLUMNS.get(name.upper(), 0) if letters else int(name)
                number -= 0 if fixed else place[letters]
                result.append(f"<{fixed}{'RC'[letters]}{number}>")
        return "".join(result)

    return _MOVABLE.sub(distance, formula)


# --- Values as openpyxl must hold them, so that it writes them without loss ---


class _ExactText(str):
    """A text that openpyxl would drop (empty) or write unprotected (only spaces)."""

    __slots__ = ()
    __hash__ = str.__hash__

    def __eq__(self, other):
        return isinstance(other, _ExactText) and str.__eq__(self, other)

    def __ne__(self, other):
        return not self == other

    def strip(self, *arguments):
        return super().strip(*arguments) or "."  # so that openpyxl asks to keep the spaces


def exact_number(value: int | float) -> int | float | str:
    """openpyxl writes 16 significant digits. Where that is not enough, give all of them."""
    number = float(value)
    return value if float(f"{number:.16g}") == number else repr(number)


_ESCAPE = re.compile("_x([0-9A-Fa-f]{4})_")


def decoded(text: str) -> str:
    """Excel writes some characters as _x000D_."""
    return _ESCAPE.sub(lambda m: chr(int(m[1], 16)), text) if "_x" in text else text


def _storable(text: str) -> str:
    """A text as it stands in a file. XML would turn a carriage return into a line feed."""
    text = text.replace("\r", "_x000D_")
    return text if text.strip() else _ExactText(text)


def set_text(cell: Cell, text: str) -> None:
    """Store a text of our own as text, whatever it looks like."""
    cell._value = _storable(re.sub("_(?=x[0-9A-Fa-f]{4}_)", "_x005F_", text))
    cell.data_type = "s"


def set_number(cell: Cell, number: int | float) -> None:
    cell._value = exact_number(number)
    cell.data_type = "n"


# --- Putting back what openpyxl changed while loading ---


class _RawHeader(HeaderFooterItem):
    """A header or footer exactly as it was. openpyxl would write it in its own way."""

    def __init__(self, text: str):
        super().__init__()
        self.raw = text

    def __bool__(self):
        return True

    def to_tree(self, tagname):
        node = Element(tagname)
        node.text = self.raw
        return node


class _RawFormat(DifferentialStyle):
    """A conditional format exactly as it was. openpyxl drops settings such as "not bold"."""

    __hash__ = object.__hash__

    def __eq__(self, other):
        return self is other

    def __ne__(self, other):
        return self is not other

    def to_tree(self, tagname=None, idx=None, namespace=None):
        return _element(self.raw)


class _RawRow(RowDimension):
    """A row with the height and marks of the file. openpyxl drops the height 0 and adds marks."""

    def __iter__(self):
        for name, value in super().__iter__():
            if name not in ("ht", "customHeight", "s", "customFormat"):
                yield name, value
        if self.styled:  # otherwise Excel ignores the format of the row
            yield "s", str(self.style_id)
            yield "customFormat", "1"
        for name, value in zip(("ht", "customHeight"), self.raw, strict=True):
            if value is not None:
                yield name, value


class _RawColumn(ColumnDimension):
    """Columns with the width and the marks of the file, for the same reason."""

    def __iter__(self):
        for name, value in super().__iter__():
            if name not in ("width", "customWidth"):
                yield name, value
        for name, value in zip(("width", "customWidth"), self.raw, strict=True):
            if value is not None:
                yield name, value


def _element(node: list):
    element = Element(node[0], node[1])
    element.text = node[2] or None
    element.extend(map(_element, node[3]))
    return element


def restore(book, package: Package) -> None:
    """Make openpyxl's workbook hold exactly what the file held."""
    styles = []
    for style in book._cell_styles:
        style = StyleArray(style)
        style.xfId = package.style_moves.get(style.xfId, 0)
        styles.append(style)
    book._cell_styles = IndexedList(styles)
    for style, node in zip(book._differential_styles.styles, package.formatting, strict=True):
        style.__class__ = _RawFormat  # in place, because the rules refer to these objects
        style.raw = node
    book.iso_dates = True  # only cells that held an ISO date are still dates afterwards
    for sheet, original in zip(book.worksheets, package.sheets, strict=True):
        _restore_cells(sheet, original, package, styles)
        for group in (sheet.row_dimensions, sheet.column_dimensions):
            for dimension in group.values():
                if dimension._style is not None:
                    old = dimension._style.xfId
                    dimension._style.xfId = package.style_moves.get(old, 0)
        for node in original.parts("cols"):
            for _, attributes, _, _ in node[3]:
                dimension = sheet.column_dimensions[get_column_letter(int(attributes["min"]))]
                dimension.__class__ = _RawColumn
                dimension.raw = attributes.get("width"), attributes.get("customWidth")
        if not original.parts("pageMargins"):
            sheet.page_margins = None  # openpyxl would write margins of its own
        for node in original.parts("headerFooter"):
            for name, _, text, _ in node[3]:
                setattr(sheet.HeaderFooter, name, _RawHeader(text))
        sheet._print_rows = sheet._print_cols = None
        sheet.print_area = None
    for (_, scope), (_, attributes, text, _) in package.names.items():
        if attributes["name"].startswith("_xlnm.") and "_FilterDatabase" not in attributes["name"]:
            kept = {k: v for k, v in attributes.items() if ":" not in k}
            owner = book if scope is None else book.worksheets[scope]
            owner.defined_names.add(DefinedName(**kept, attr_text=text))
    if not package.properties.get("creator"):
        book.properties.creator = None  # openpyxl would name itself as the author
    if book.calculation is None:
        book.calculation = CalcProperties()
    book.calculation.fullCalcOnLoad = True


def _restore_cells(sheet, original: Sheet, package: Package, styles: list) -> None:
    # openpyxl keeps the cells in the order of the file and adds others after them.
    stored = iter(sheet._cells.items())
    count = 0
    for row, attributes, cells in package.rows(original):
        dimension = sheet.row_dimensions.get(row)
        if dimension is not None:
            dimension.__class__ = _RawRow
            dimension.raw = attributes.get("ht"), attributes.get("customHeight")
            dimension.styled = _true(attributes.get("customFormat"))
        for column, style, kind, value in cells:
            place, cell = next(stored)
            if place != (row, column):
                raise RefusalError("CHECK_FAILED")
            count += 1
            if type(cell) is MergedCell and kind is not None:
                # A value under a merged range is hidden in Excel, but it is there.
                cell = sheet._cells[place] = Cell(sheet, row, column)
                _set_formula(cell, kind, value)
            cell._style = styles[style]
            if kind == "n":
                held = cell._value
                set_number(cell, held if type(held) in (int, float) else float(value))
            elif kind == "s":
                cell.data_type = "s"
                if "\r" in value or "x005F_" in value or not value.strip():
                    cell._value = _storable(value)
                elif cell._value is None:
                    cell._value = value
            elif kind == "F":
                _set_formula(cell, kind, value)
            elif kind is None and type(cell) is Cell:
                cell._value = "" if cell.hyperlink else None
                cell.data_type = "n"
            elif kind in ("b", "e", "d") and cell._value is None:
                cell.data_type = kind
                cell._value = {"b": bool, "e": str, "d": from_ISO8601}[kind](
                    int(value) if kind == "b" else value
                )
    for cell in islice(sheet._cells.values(), count, None):
        cell._style = None
        if type(cell) is Cell:
            cell._value = "" if cell.hyperlink else None  # "" makes openpyxl write the link
            cell.data_type = "n"


def _set_formula(cell: Cell, kind: str, value) -> None:
    if kind in ("f", "F", "a"):
        cell.data_type = "f"
    if kind == "f":
        cell._value = f"={value}"
    elif kind == "F":
        cell._value = f"={value[1]}"
    elif kind == "a":
        cell._value = ArrayFormula(ref=value[0], text=f"={value[1]}")


# --- Comparing the saved file with the original ---

_ROW_SETTINGS = ("hidden", "outlineLevel", "collapsed", "thickTop", "thickBot", "customHeight")


def _true(text: str | None) -> bool:
    return text not in (None, "", "0", "false")


def _content_rows(package: Package, sheet: Sheet, end: int, extra: list | None = None):
    """The rows in a form that is equal for equal content. Cells from column end on go to extra."""
    formats = package.formats
    for index, attributes, cells in package.rows(sheet):
        result = []
        for column, style, kind, value in cells:
            if column >= end:
                extra.append((index, column))
                continue
            code = formats[style]
            if kind is None:
                if code == "General":
                    continue
            elif kind == "n":
                value = float(value)
            elif kind == "s":
                value = decoded(value.replace("\r", "_x000D_"))
            elif kind == "F":
                first, value = value
                if relative(value, (index, column)) != relative(first.text, first.place):
                    value = None  # moved wrongly, so it equals nothing in the other file
                kind = "f"
            elif kind == "d":
                value = to_excel(from_ISO8601(value))
            result.append((column, kind, value, code))
        settings = [name for name in _ROW_SETTINGS if _true(attributes.get(name))]
        height = attributes.get("ht")
        height = None if height is None else float(height)  # 0 is a height too
        if result or settings or height is not None or _true(attributes.get("customFormat")):
            settings = [(name, attributes[name].replace("true", "1")) for name in settings]
            if _true(attributes.get("customFormat")):
                settings.append(("s", formats[int(attributes.get("s", 0))]))
            yield index, height, settings, result


_COMPUTED = frozenset(
    "count manualBreakCount r:id outlineLevelCol xml:space activeTab "
    "filterPrivacy defaultThemeVersion date1904".split()  # date1904 has its own check
)


def _same(name: str, old: str, new: str | None) -> bool:
    if old == new or name in _COMPUTED or name in _SAVE_MARKS:
        return True
    if new is None:
        return old in ("", "none") or (name == "tint" and _NUMBER.fullmatch(old) and not float(old))
    if name == "sqref":
        return set(old.split()) == set(new.split())
    old, new = ({"true": "1", "false": "0"}.get(text, text) for text in (old, new))
    if old == new:
        return True
    if not _NUMBER.fullmatch(old) or not _NUMBER.fullmatch(new):
        return False
    return abs(float(old) - float(new)) <= 1e-12 * abs(float(old))


def _kept(old: list, new: list, ignored: tuple = ()) -> bool:
    """Whether everything in the old node is also in the new one. openpyxl adds defaults."""
    for name, value in old[1].items():
        if name not in ignored and not _same(name, value, new[1].get(name)):
            return False
    if old[2] != new[2]:
        return False
    names = {child[0] for child in old[3]}
    children = [child for child in new[3] if child[0] in names]
    if len(children) != len(old[3]):
        return False
    return all(a[0] == b[0] and _kept(a, b) for a, b in zip(old[3], children, strict=True))


def _links(sheet: Sheet) -> dict:
    """Hyperlinks by cell. In a merged range the first cell stands for all."""
    anchors = {}
    for top, left, bottom, right in sheet.merged:
        for row in range(top, bottom + 1):
            anchors.update(((row, c), (top, left)) for c in range(left, right + 1))
    result = {}
    for node in sheet.parts("hyperlinks"):
        for _, a, _, _ in node[3]:
            target = sheet.links[a["r:id"]][1] if "r:id" in a else None
            link = (target, *(a.get(key) for key in ("location", "tooltip", "display")))
            top, left, bottom, right = area(a["ref"])
            for row in range(top, bottom + 1):
                for column in range(left, right + 1):
                    result[anchors.get((row, column), (row, column))] = link
    return result


def _rules(package: Package, sheet: Sheet) -> dict:
    """Conditional formatting: cells -> rules, each with the format that it applies."""
    result = {}
    for node in sheet.parts("conditionalFormatting"):
        rules = result.setdefault(frozenset(node[1].get("sqref", "").split()), [])
        for rule in node[3]:
            number = rule[1].get("dxfId")
            applied = [] if number is None else [package.formatting[int(number)]]
            rules.append([rule[0], rule[1], rule[2], rule[3] + applied])
    return result


def _columns(package: Package, sheet: Sheet) -> list:
    """Column settings, without those that say nothing. A width of 0 says something."""
    result = []
    for node in sheet.parts("cols"):
        for _, attributes, _, _ in node[3]:
            kept = {k: v.replace("true", "1") for k, v in attributes.items() if _true(v)}
            kept.pop("style", None)
            if "width" in attributes:
                kept["width"] = float(attributes["width"])
            code = package.formats[int(attributes.get("style", 0))]
            if code != package.formats[0]:
                kept["style"] = code
            if kept.keys() - {"min", "max"}:
                result.append(kept)
    return result


_SETTINGS = (
    "sheetPr sheetViews sheetFormatPr autoFilter dataValidations printOptions pageMargins "
    "pageSetup headerFooter rowBreaks colBreaks"
).split()


def _same_settings(old: Package, a: Sheet, new: Package, b: Sheet) -> bool:
    if sorted(a.merged) != sorted(b.merged) or _links(a) != _links(b):
        return False
    if _columns(old, a) != _columns(new, b):
        return False
    groups = [(a.parts(name), b.parts(name)) for name in _SETTINGS if a.parts(name)]
    protection = [n for n in a.parts("sheetProtection") if _true(n[1].get("sheet"))]
    groups.append((protection, b.parts("sheetProtection")))
    rules = _rules(old, a), _rules(new, b)
    if rules[0].keys() != rules[1].keys():
        return False
    groups += [(rules[0][cells], rules[1][cells]) for cells in rules[0]]
    tables = [{t[1].get("displayName"): t for t in s.tables.values()} for s in (a, b)]
    if tables[0].keys() != tables[1].keys():
        return False
    for name, table in tables[0].items():
        if not _kept(table, tables[1][name], ignored=("id",)):
            return False
    return all(
        len(first) == len(second) and all(map(_kept, first, second)) for first, second in groups
    )


_DESCRIPTION = frozenset(
    "category contentStatus creator description identifier keywords language lastModifiedBy "
    "revision subject title version".split()
)


def _same_book(old: Package, new: Package) -> bool:
    properties = [{k: v for k, v in p.properties.items() if k in _DESCRIPTION} for p in (old, new)]
    if properties[0] != properties[1]:
        return False
    if [(s.name, s.state) for s in old.sheets] != [(s.name, s.state) for s in new.sheets]:
        return False
    names = [
        {key: node for key, node in package.names.items() if key[0] != "_xlnm._filterdatabase"}
        for package in (old, new)
    ]
    if names[0].keys() != names[1].keys():
        return False
    if not all(_kept(node, names[1][key]) for key, node in names[0].items()):
        return False
    for name in ("workbookPr", "workbookProtection", "bookViews"):
        first, second = ([n for n in p.tree[3] if n[0] == name] for p in (old, new))
        if len(first) > len(second) or not all(map(_kept, first, second)):
            return False
    dates = [
        any(_true(n[1].get("date1904")) for n in p.tree[3] if n[0] == "workbookPr")
        for p in (old, new)
    ]
    return dates[0] == dates[1]


def differs(old: Package, new: Package, changed: Sheet, added: range, rows: range) -> bool:
    """Whether the new file lost or changed anything. In one sheet, columns were added."""
    if not _same_book(old, new):
        return True
    for a, b in zip(old.sheets, new.sheets, strict=True):
        extra = []
        end = added.start if a is changed else MAX_COLUMN + 1
        pairs = zip_longest(
            _content_rows(old, a, end, extra=[]), _content_rows(new, b, end, extra=extra)
        )
        if any(first != second for first, second in pairs):
            return True
        if any(row not in rows or column not in added for row, column in extra):
            return True
        if not _same_settings(old, a, new, b):
            return True
    return False
