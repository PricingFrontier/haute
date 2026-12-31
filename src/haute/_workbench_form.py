"""The workbench's form: its canonical shape (specs/workbench).

The form is what the workbench edits: the schema of typed tables the quote is keyed into,
the sheets, each a stack of sections holding Tables and Collections that show those tables'
columns, Charts that plot them, Headings that name them and the Imports and Exports that
will fill them and take them out, and the sample quote typed into them while building. A
project keeps it as the files of its pipeline folder's ``workbench/`` folder, which
`_workbench_folder` reads and writes. A release ships it, and the quote store keeps it, as
one document (`render_form`) with one spelling: every field is written, defaults included.
An unknown field is refused by name.

Every form holds Haute's own input table, ``quote_details``, first: the details of a quote
(its reference, name, insured, broker, dates and currency, its stage, who it is with and
whether it is archived, which the underwriter app sets itself, whether it is a renewal, and
its option, which the app sets too). Its structure is Haute's and a form that changes it is
refused; a form read or saved without it has it added, and one holding its columns as an
earlier Haute wrote them has the newer ones added after them, the one exception to nothing
migrating, so a project written before either takes them on. Second is Haute's
``transaction_details`` (``haute._workbench_transaction``), what each entry of the quotes is and
charges, added the same way: Haute's columns lead it, and the project adds its own after them.
Every table but ``quote_details`` leads with the quote's identity, its reference and option,
locked, added the same way to a table without it unless a column of the table's own holds
either name.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Annotated, Any, Literal, NamedTuple

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Discriminator,
    Field,
    Strict,
    Tag,
    WithJsonSchema,
    field_validator,
    model_validator,
)

from haute._explore_pivots import PIVOT_DECIMAL_PLACES_MAX
from haute._hashing import content_hash_bytes
from haute._json_safe import to_json_safe
from haute._workbench_config import WorkbenchError
from haute._workbench_transaction import (
    CHARGE_NAMES,
    CHARGE_TYPED_ON,
    EFFECTIVE_RATES,
    ENTRY_NAMES,
    ENTRY_OPTIONS,
    FEE,
    FULL_TERM_PREMIUM,
    HAUTE_INPUTS,
    HAUTE_NAMES,
    TRANSACTION_NAME,
    TRANSACTION_TYPES,
    WORKED_OUT,
    TransactionType,
    priced_on,
    raw_transaction,
)

#: The column types of the Quote Input's tables (``haute._api_input_schema.ColumnType``).
ColumnType = Literal["int", "float", "str", "bool", "date"]

#: How a many-row table's index gets its values: Haute numbers the rows 1, 2, 3; the
#: underwriter types them (in a table of outputs alone, the pricing gives them); or the table
#: has a row for each of the index's allowed values, read from a params file's column.
IndexKind = Literal["numbered", "typed", "values"]

#: The longest table or column name the quote store keeps: PostgreSQL's limit for an
#: identifier, so no database shortens one and two long names never become one.
STORE_NAME_LENGTH = 63

#: Portable Text index limits. SQL Server's complete primary key is at most 900 bytes:
#: reserve 40 supplementary reference characters (160 bytes), and a BIGINT option (8).
INDEX_TEXT_LENGTH = 255
INDEX_TEXT_UTF16_LENGTH = 366


def utf16_units(value: str) -> int:
    """How many UTF-16 code units *value* is, as SQL Server counts a text."""
    return sum(2 if ord(character) > 0xFFFF else 1 for character in value)


def index_text_limit(value: str) -> str | None:
    """The first Text index limit *value* exceeds, in the words used by validation."""
    if len(value) > INDEX_TEXT_LENGTH:
        return f"{INDEX_TEXT_LENGTH} characters"
    if utf16_units(value) > INDEX_TEXT_UTF16_LENGTH:
        return f"{INDEX_TEXT_UTF16_LENGTH} UTF-16 code units"
    return None


#: How a number column shows: the Explore pivot's number formats
#: (``haute._explore_pivots.PIVOT_NUMBER_FORMATS``).
ColumnFormat = Literal[
    "general", "number", "percent", "currency_gbp", "currency_usd", "currency_eur"
]

#: How tall a Table's rows or a Collection's boxes are: Haute's compact ones, or roomier ones.
Density = Literal["compact", "comfortable"]

#: The lines a Table draws: between its rows and before each output column, between every
#: column too, or none.
TableGridlines = Literal["rows", "all", "none"]

#: How a Table's header, or a Collection, shows its labels: as written, or in capitals.
TableHeader = Literal["caps", "plain"]

#: Which way a Table's labels read: level, turned to read upwards or downwards, or their
#: letters stacked one under another.
HeaderOrientation = Literal["horizontal", "up", "down", "stacked"]

#: How heavy a Table's lines, a Collection's boxes' borders or either's frame are: 1, 2 or
#: 3 pixels.
LineWeight = Literal["thin", "medium", "thick"]

#: How a Table's gridlines, or a Collection's boxes' borders, are drawn.
LineStyle = Literal["solid", "dashed", "dotted"]

#: Where a Table column's, or a Collection field's, values or label sit across it: as its
#: type puts them, numbers on the right, or as chosen; a label while ``auto`` sits as its
#: component puts it.
ColumnAlign = Literal["auto", "left", "center", "right"]

#: The sizes a Table's or a Collection's text is in, in pixels.
FontSize = Literal[10, 11, 12, 13, 14, 16, 18]

#: How narrow and how wide a Table's column, or a Collection's boxes, can be set, in pixels,
#: as the view's properties panel takes them (``frontend/src/utils/workbenchForm.ts``).
COLUMN_WIDTH_MIN = 24
COLUMN_WIDTH_MAX = 1000

#: How little and how much of its field a Collection's label beside its box can take, in
#: percent, as the view's properties panel takes them, so the box always keeps some.
LABEL_WIDTH_MIN = 1
LABEL_WIDTH_MAX = 99

#: Where a Collection's labels sit: above its boxes, or beside them.
CollectionLabels = Literal["above", "beside"]

#: A colour the sheets are drawn in, as ``#RRGGBB`` in capitals: one spelling, as the picker
#: writes it.
Colour = Annotated[str, Field(pattern=r"^#[0-9A-F]{6}$")]

#: How a Chart draws its values: as columns, a line, a filled area, or the slices of a pie.
ChartType = Literal["column", "line", "area", "pie"]

#: Where a Chart's legend sits, or none.
ChartLegend = Literal["bottom", "top", "left", "right", "none"]

#: How large a Heading's text is: a sheet's title, a section's heading, or a label.
HeadingSize = Literal["large", "medium", "small"]

#: Where a Heading's text sits across its width.
HeadingAlign = Literal["left", "center", "right"]

#: Whether the underwriter can close a section to a bar naming it, and how it starts: never
#: closed, open, or closed.
SectionCollapse = Literal["never", "open", "closed"]

#: How an Import fills a many-row table: its rows replaced, added to, or updated by the
#: table's keys, the rows no key matches added.
ImportMode = Literal["replace", "append", "update"]

#: Whether an Export's file heads each column by its name or by its label, and holds each
#: value as the quote holds it or as the sheets show it, in its column's format.
ExportHeaders = Literal["names", "labels"]
ExportValues = Literal["raw", "formatted"]
#: How a workbook of cells shows its dates: year first, as in the US, or day first.
ExportDates = Literal["yyyy-mm-dd", "mm/dd/yyyy", "dd/mm/yyyy"]
#: What heads a block's columns in an Excel workbook of cells: their labels, their names,
#: or nothing, its rows starting at its top-left cell.
ExportHeader = Literal["labels", "names", "none"]

#: The furthest down a workbook's sheet an Import's header row can be, as the view's
#: properties panel takes it (``frontend/src/utils/workbenchForm.ts``).
HEADER_ROW_MAX = 100

#: A query parameter's name, as ``:name`` in an Import's query: an identifier.
PARAMETER_NAME = r"^[A-Za-z_][A-Za-z0-9_]*$"

#: What a condition tests its column's value for: a tick box ticked or not; any other
#: column filled or empty, or equal to a value or not; a Text column holding a value, at its
#: start or its end, or not; a Text or number column one of some values or none of them; a
#: number or a Date above, at least, below or at most a value.
ConditionTest = Literal[
    "ticked",
    "not_ticked",
    "filled",
    "empty",
    "equals",
    "not_equals",
    "contains",
    "not_contains",
    "starts_with",
    "ends_with",
    "one_of",
    "not_one_of",
    "above",
    "at_least",
    "below",
    "at_most",
]

#: The most days a Date's test against another Date adds to its day or takes away: a hundred
#: years, so every day both sides count stays a whole number they hold exactly.
DAYS_MAX = 36_500

#: The days added to another Date field's day before a Date is compared with it.
Days = Annotated[int, Strict(), Field(ge=-DAYS_MAX, le=DAYS_MAX)]


#: A sample cell as typed: text, or a tick. Strict, so a number or a null is refused.
Cell = Annotated[str, Strict()] | Annotated[bool, Strict()]

#: How tall a new sheet's one section is: the whole sheet until another is added, as the
#: view starts a new sheet (``frontend/src/utils/sheetGeometry.ts``).
BLANK_SECTION_HEIGHT = 560

#: How wide a new form's sheet is, as the view starts one (``frontend/src/utils/sheetGeometry.ts``).
BLANK_SHEET_WIDTH = 1280

#: The most rows a Table starts with, and columns a Collection lays its boxes in, as the
#: view's properties panel takes them (``frontend/src/utils/workbenchForm.ts``).
TABLE_ROWS_MAX = 50
COLLECTION_COLUMNS_MAX = 12


class WorkbenchFormError(WorkbenchError):
    """The form folder cannot be read as a form: a file unreadable, not JSON or misshapen,
    or the folder not the files its index names."""


class _Strict(BaseModel):
    # Python reads ``NaN`` and ``Infinity`` in JSON, which has neither: as an end of a range each
    # value would keep to it, and as an amount charged no sum could be made with it.
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


#: The longest name a sheet's title makes.
SHEET_NAME_MAX = 64


def sheet_name(title: str) -> str:
    """The name a sheet's title makes, its file's name: lower case, each run of other
    characters than ASCII letters and digits one ``_``, none at either end, 64 at most."""
    name = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")
    return name[:SHEET_NAME_MAX].rstrip("_")


class _Placed(_Strict):
    """A widget's name and its place in its section, in pixels from the section's top-left
    corner. The name is the builder's, which the editor gives it as it adds or copies it and
    changes in its panel: it names the component's file and places it in its sheet's file,
    and the folder holds it to an identifier no other component has whatever its case
    (``haute._workbench_folder.folder_name_problems``)."""

    id: str
    name: str
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    w: int = Field(gt=0)
    h: int = Field(gt=0)


class FieldRef(_Strict):
    """A schema column a widget shows, by its table's name and its own (READ-23)."""

    table: str
    column: str


class Condition(_Strict):
    """A test of the value in a one-row table's column, the column by table and column name.

    The shape is all the file holds a condition to. Whether its column, test and values
    fit one another is ``haute._workbench_visibility.condition_fits``'s question, asked
    where conditions are tested: retyping a column can unfit a condition the form holds.
    """

    table: str
    column: str
    op: ConditionTest
    #: As typed: none for the ticks, ``filled`` and ``empty``, one or more for ``one_of``
    #: and ``not_one_of``, else one, or none while ``field`` gives it.
    values: list[Annotated[str, Strict()]] = Field(default_factory=list)
    #: Another one-row input table's column of the same type, whose value a test of one
    #: value tests against in place of one typed.
    field: FieldRef | None = None
    #: Added to that field's day when the column is a Date.
    days: Days = 0


class RowTest(_Strict):
    """A test a row of a many-row table must pass: a ``Condition``'s column, test and values,
    its table the condition's that holds it, and another column of the same row, by name,
    to test against."""

    column: str
    op: ConditionTest
    values: list[Annotated[str, Strict()]] = Field(default_factory=list)
    field: str | None = None
    days: Days = 0


class RowsCondition(_Strict):
    """A many-row table's rows, by table name, passing all of its tests in the same row: any
    of them, or every one, as ``rows`` says."""

    table: str
    rows: Literal["any", "every"]
    where: list[RowTest] = Field(min_length=1)


#: What a count or a total tests its number for.
CountTest = Literal["equals", "not_equals", "above", "at_least", "below", "at_most"]


class RowCount(_Strict):
    """How many of a many-row table's rows, by table name, pass all of its tests in the same
    row: every row while it has none."""

    table: str
    where: list[RowTest]
    op: CountTest
    count: Annotated[int, Strict(), Field(ge=0)]


#: Which total of a number column's values a total takes.
TotalKind = Literal["sum", "min", "max", "average"]


class RowTotal(_Strict):
    """A total of a number column's values in the rows of a many-row table, by table name,
    passing all of its tests in the same row, every row while it has none, tested against
    a number typed as text."""

    table: str
    total: TotalKind
    column: str
    where: list[RowTest]
    op: CountTest
    value: Annotated[str, Strict()]


def _condition_kind(value: Any) -> str:
    """Which entry of a ``show_when`` *value* is, by its fields: a group holds
    ``conditions``, a total ``total``, a count ``count``, a condition in any or every row
    ``rows``; anything else is read as one, which then refuses it."""
    fields = value if isinstance(value, dict) else getattr(type(value), "model_fields", {})
    if "conditions" in fields:
        return "group"
    if "total" in fields:
        return "total"
    if "count" in fields:
        return "count"
    return "rows" if "rows" in fields else "one"


_ONE_CONDITION = (
    Annotated[Condition, Tag("one")]
    | Annotated[RowsCondition, Tag("rows")]
    | Annotated[RowCount, Tag("count")]
    | Annotated[RowTotal, Tag("total")]
)

#: One condition: of a one-row table's column, or of a many-row table's rows.
SingleCondition = Annotated[_ONE_CONDITION, Discriminator(_condition_kind)]

#: A condition on a many-row table's rows.
ListCondition = RowsCondition | RowCount | RowTotal


#: How many of a ``show_when``'s or a group's conditions must hold: all, any, or at least a
#: number of them.
Match = Literal["all", "any"] | Annotated[int, Strict(), Field(ge=1)]


class ConditionGroup(_Strict):
    """Conditions that count as one: holding while all of them hold, any, or at least a
    number of them, as ``match`` says. A group holds no group."""

    match: Match
    conditions: list[SingleCondition] = Field(min_length=1)


#: An entry of a ``show_when``: one condition or a group of them.
ShowWhenEntry = Annotated[
    _ONE_CONDITION | Annotated[ConditionGroup, Tag("group")], Discriminator(_condition_kind)
]


class ShowWhen(_Strict):
    """When a sheet, a section, a widget or a widget's field shows: always, without
    conditions; else while all of them hold, any, or at least a number of them, as ``match``
    says, each a condition or a group of them."""

    match: Match = "all"
    conditions: list[ShowWhenEntry] = Field(default_factory=list)


class ColumnLook(_Strict):
    """How one of a Table's columns, or one of a Collection's fields, looks and when it shows,
    its field by table and column name: each colour the component's own while None, its values
    placed as its type puts them, or as the Collection places its boxes', while ``align`` is
    ``auto``, its label as its component places its labels while ``header_align`` is, and
    over a Table's column as its values sit while the Table's is too, while ``width`` is
    None, a Table's column as wide as the grid makes it and a Collection's box as wide as the
    Collection makes it, and shown with its component while ``show_when`` has no
    conditions."""

    table: str
    column: str
    #: Its label's fill and text, and its cells', or its box's, fill and text.
    header_color: Colour | None = None
    header_font_color: Colour | None = None
    header_align: ColumnAlign = "auto"
    cell_color: Colour | None = None
    font_color: Colour | None = None
    bold: bool = False
    align: ColumnAlign = "auto"
    width: int | None = Field(default=None, ge=COLUMN_WIDTH_MIN, le=COLUMN_WIDTH_MAX)
    show_when: ShowWhen = Field(default_factory=ShowWhen)


#: A column look's fields that are not how it looks: its field and when it shows.
_NOT_ITS_LOOK = {"table", "column", "show_when"}

#: A column look's look that changes nothing: with a ``show_when`` without conditions, which
#: always shows whatever its ``match``, a look no Table or Collection holds, as a column
#: without a look of its own has none.
_PLAIN_LOOK = ColumnLook(table="", column="").model_dump(exclude=_NOT_ITS_LOOK)


def _check_column_looks(widget_id: str, fields: list[FieldRef], looks: list[ColumnLook]) -> None:
    """Refuse a component's look for a column it does not show, a second look for one column,
    or a look that changes nothing."""
    shown = {(field.table, field.column) for field in fields}
    seen: set[tuple[str, str]] = set()
    for look in looks:
        at = (look.table, look.column)
        name = f"{look.table}.{look.column}"
        if at not in shown:
            raise ValueError(f"widget {widget_id} has a look for {name}, which it does not show")
        if at in seen:
            raise ValueError(f"widget {widget_id} has two looks for {name}")
        seen.add(at)
        if look.model_dump(exclude=_NOT_ITS_LOOK) == _PLAIN_LOOK and not look.show_when.conditions:
            raise ValueError(
                f"widget {widget_id}'s look for {name} changes nothing: a column without a "
                "look of its own has none"
            )


class TableInputWidget(_Placed):
    """A Table: a grid showing columns of many-row schema tables, each of its columns given
    a look of its own looking as its ``column_looks`` entry says."""

    type: Literal["tableInput"]
    title: str = ""
    fields: list[FieldRef] = Field(default_factory=list)
    show_when: ShowWhen = Field(default_factory=ShowWhen)
    #: Whether the underwriter can close it to its title row, and how it starts: display
    #: only, the space under it kept.
    collapse: SectionCollapse = "never"
    rows: int = Field(default=3, ge=1, le=TABLE_ROWS_MAX)
    # How the grid looks, whether its rows are a set structure, none inserted or
    # deleted, whether it is transposed, its fields down its side and its rows across, and
    # whether its fields' schema groups head their labels: by default numbered, compact,
    # lined between rows, striped, not fixed, its header as written, framed, not
    # transposed and without groups.
    row_numbers: bool = True
    density: Density = "compact"
    gridlines: TableGridlines = "rows"
    striped: bool = True
    fixed_rows: bool = False
    header: TableHeader = "plain"
    frame: bool = True
    transposed: bool = False
    groups: bool = False
    # Its text, its header, its lines and its frame, as a spreadsheet's are set: by default
    # 12px text, its header's the same size, or a pixel smaller in capitals, bold, level and
    # unwrapped, filled and coloured as the sheets' theme says, each label placed as its
    # column's look says, thin solid gridlines and a thin frame, coloured as the theme says.
    font_size: FontSize = 12
    header_font_size: FontSize | None = None
    header_bold: bool = True
    header_wrap: bool = False
    header_orientation: HeaderOrientation = "horizontal"
    header_color: Colour | None = None
    header_font_color: Colour | None = None
    header_align: ColumnAlign = "auto"
    grid_color: Colour | None = None
    grid_weight: LineWeight = "thin"
    grid_style: LineStyle = "solid"
    frame_color: Colour | None = None
    frame_weight: LineWeight = "thin"
    #: The looks of the columns given one of their own, each a column it shows, in no set
    #: order.
    column_looks: list[ColumnLook] = Field(default_factory=list)

    @model_validator(mode="after")
    def _looks_at_its_columns(self) -> TableInputWidget:
        _check_column_looks(self.id, self.fields, self.column_looks)
        return self


class CollectionWidget(_Placed):
    """A Collection: boxes showing columns of one-row schema tables, ``columns`` across, with
    a gap across it wherever one of its ``spacers`` sits among them, each of its fields given
    a look of its own looking as its ``column_looks`` entry says."""

    type: Literal["collection"]
    title: str = ""
    fields: list[FieldRef] = Field(default_factory=list)
    show_when: ShowWhen = Field(default_factory=ShowWhen)
    #: Whether the underwriter can close it to its title row, and how it starts: display
    #: only, the space under it kept.
    collapse: SectionCollapse = "never"
    columns: int = Field(default=3, ge=1, le=COLLECTION_COLUMNS_MAX)
    # How its boxes look: by default labelled above, comfortable and framed.
    labels: CollectionLabels = "above"
    density: Density = "comfortable"
    frame: bool = True
    # Its text, its labels, its boxes and its frame, as a Table's are set: by default 12px
    # text, its labels the same size, or a pixel smaller in capitals, as written, neither
    # bold nor wrapped, unfilled, coloured as the sheets' theme says, at their fields'
    # start and, beside their boxes, two fifths of a field wide; its boxes' borders thin and
    # solid, coloured as the theme says, their values placed as their types put them, and
    # each box as wide as its label leaves; a thin frame, coloured as the theme says.
    font_size: FontSize = 12
    header: TableHeader = "plain"
    header_font_size: FontSize | None = None
    header_bold: bool = False
    header_wrap: bool = False
    header_color: Colour | None = None
    header_font_color: Colour | None = None
    header_align: ColumnAlign = "auto"
    label_width: int | None = Field(default=None, ge=LABEL_WIDTH_MIN, le=LABEL_WIDTH_MAX)
    box_style: LineStyle = "solid"
    box_weight: LineWeight = "thin"
    box_color: Colour | None = None
    box_align: ColumnAlign = "auto"
    box_width: int | None = Field(default=None, ge=COLUMN_WIDTH_MIN, le=COLUMN_WIDTH_MAX)
    frame_color: Colour | None = None
    frame_weight: LineWeight = "thin"
    #: The looks of the fields given one of their own, each a column it shows, in no set
    #: order.
    column_looks: list[ColumnLook] = Field(default_factory=list)
    #: Each spacer the number of its fields before it, in order, two at one place a wider
    #: gap; the fields after one start a new row.
    spacers: list[Annotated[int, Field(ge=0)]] = Field(default_factory=list)

    @model_validator(mode="after")
    def _spaces_its_fields(self) -> CollectionWidget:
        if self.spacers != sorted(self.spacers):
            raise ValueError(
                f"widget {self.id}'s spacers are out of order: each is the number of fields "
                "before it, in order"
            )
        if self.spacers and self.spacers[-1] > len(self.fields):
            raise ValueError(
                f"widget {self.id} has a spacer after {self.spacers[-1]} fields, but shows "
                f"{len(self.fields)}"
            )
        return self

    @model_validator(mode="after")
    def _looks_at_its_columns(self) -> CollectionWidget:
        _check_column_looks(self.id, self.fields, self.column_looks)
        return self


class ChartWidget(_Placed):
    """A Chart: number columns plotted, of one-row tables a point each, or of many-row tables
    whose rows line up a series each over their rows. It takes nothing typed."""

    type: Literal["chart"]
    title: str = ""
    fields: list[FieldRef] = Field(default_factory=list)
    show_when: ShowWhen = Field(default_factory=ShowWhen)
    #: What names the rows of its many-row tables, as a field is named; None numbers them.
    category: FieldRef | None = None
    # How it draws: by default columns, upright, unstacked, the legend at the bottom and no
    # data labels.
    chart_type: ChartType = "column"
    orientation: Literal["vertical", "horizontal"] = "vertical"
    stacked: bool = False
    legend: ChartLegend = "bottom"
    data_labels: bool = False


class HeadingWidget(_Placed):
    """A Heading: text naming a section of the sheet, or the sheet itself, with a line under
    it saying what the section is for. It shows no schema columns and takes nothing typed."""

    type: Literal["heading"]
    text: str = ""
    #: Under the text; empty for none.
    description: str = ""
    show_when: ShowWhen = Field(default_factory=ShowWhen)
    size: HeadingSize = "medium"
    align: HeadingAlign = "left"


class TextBoxWidget(_Placed):
    """A Text Box: a box an underwriter types free text into, over as many lines as they
    like, under its column's label. Its column is one Text input of a one-row schema table,
    ``fields`` holding it, none until chosen; a column of another kind is the component's
    problem, as a Collection's is. What is typed is the column's value, saved, priced and
    stored as any input's."""

    type: Literal["textBox"]
    fields: list[FieldRef] = Field(default_factory=list, max_length=1)
    show_when: ShowWhen = Field(default_factory=ShowWhen)


def _check_once(widget_id: str, things: str, keys: list[str]) -> None:
    """Refuse a key a button's list holds twice: one name per column, one per table."""
    seen: set[str] = set()
    for key in keys:
        if key in seen:
            raise ValueError(f"widget {widget_id} has {key!r} twice among its {things}")
        seen.add(key)


def _check_column_texts(widget_id: str, block: ExportBlock) -> None:
    """Refuse a block's texts for a column it does not write, a second entry for one column,
    or an entry whose texts are both blank, as a column without texts of its own has none."""
    seen: set[str] = set()
    for texts in block.column_texts:
        name = f"{block.table}.{texts.column}"
        if texts.column not in block.columns:
            raise ValueError(
                f"widget {widget_id} has texts for {name}, which its table does not write"
            )
        if texts.column in seen:
            raise ValueError(f"widget {widget_id} has texts for {name} twice")
        seen.add(texts.column)
        if not texts.label.strip() and not texts.empty_text.strip():
            raise ValueError(
                f"widget {widget_id}'s texts for {name} are both blank: a column without "
                "texts of its own has none"
            )


class CsvImport(_Strict):
    """A CSV the underwriter picks as they press the Import, its fields split by its
    ``delimiter``, found from the file while ``auto``."""

    format: Literal["csv"]
    delimiter: Literal["auto", "comma", "semicolon", "tab"]


class ExcelImport(_Strict):
    """A sheet of an Excel workbook the underwriter picks, its columns named by its
    ``header_row``, counted from 1, and its rows those under it."""

    format: Literal["excel"]
    #: The workbook's sheet by its name; empty for its first.
    sheet: str
    header_row: int = Field(ge=1, le=HEADER_ROW_MAX)


class QueryParameter(_Strict):
    """A ``:name`` in an Import's query, given the value of a column by table and column name."""

    name: Annotated[str, Field(pattern=PARAMETER_NAME)]
    table: str
    column: str


class SqlImport(_Strict):
    """A query run on a named connection, whose credentials the environment holds, never
    the form, each of its parameters given the value of the column bound to it."""

    format: Literal["sql"]
    #: The connection by name; empty while none is chosen.
    connection: str
    query: str
    parameters: list[QueryParameter]


class HttpImport(_Strict):
    """A request to a named connection's API (``provider = "http"``), whose base URL is the
    one host it reaches: its ``method``, its ``path`` after the base URL, each ``{name}`` in
    it a parameter's value, its ``parameters`` as a query's, and ``rows``, where the
    answer's rows are, a dotted path of keys, empty for the answer itself."""

    format: Literal["http"]
    #: The connection by name; empty while none is chosen.
    connection: str
    method: Literal["GET", "POST"]
    path: str
    parameters: list[QueryParameter]
    rows: str


ImportSource = Annotated[
    CsvImport | ExcelImport | SqlImport | HttpImport, Field(discriminator="format")
]


class ColumnName(_Strict):
    """A column of the table an Import fills, by name, and the name of the column it is read
    from in the file or the query's answer."""

    column: str
    name: Annotated[str, Field(min_length=1, pattern=r"\S")]


class ImportWidget(_Placed):
    """An Import: a button an underwriter presses to fill an input table from a file or a
    database. It shows no schema columns and takes nothing typed; nothing runs it yet, so
    it is drawn disabled where the sheets are used."""

    type: Literal["import"]
    #: The text on the button.
    label: str
    show_when: ShowWhen = Field(default_factory=ShowWhen)
    source: ImportSource
    #: The input table it fills, by name; None while it fills none.
    table: str | None
    mode: ImportMode
    #: The columns of its table read from a column named otherwise, in no set order; a column
    #: without one is read from the column of its own name or label, whatever its case.
    column_names: list[ColumnName]
    #: A one-row table's column beside whose cell it is also offered, a lookup, one of its
    #: parameters' columns; None for none.
    lookup: FieldRef | None = None

    @model_validator(mode="after")
    def _names_each_once(self) -> ImportWidget:
        if self.column_names and self.table is None:
            raise ValueError(f"widget {self.id} names columns but fills no table")
        _check_once(self.id, "column names", [named.column for named in self.column_names])
        if isinstance(self.source, SqlImport | HttpImport):
            _check_once(self.id, "parameters", [given.name for given in self.source.parameters])
        return self


class _FileExport(_Strict):
    """A file an Export writes: its name, each ``{name}`` in it standing for the quote's
    value of that column of quote_details, its extension left out, how its columns are
    headed and how its values are written."""

    file_name: str
    headers: ExportHeaders
    values: ExportValues


class CsvExport(_FileExport):
    """A CSV of the one table an Export exports, its fields split by its ``delimiter``."""

    format: Literal["csv"]
    delimiter: Literal["comma", "semicolon", "tab"]


class ExcelExport(_FileExport):
    """An Excel workbook of a sheet per table an Export exports, each named by its table."""

    format: Literal["excel"]


class TrueFalseText(_Strict):
    """What an Excel workbook of cells writes for a True/false column in place of Excel's
    TRUE and FALSE: ``true`` for a ticked box, ``false`` for one unticked or empty, each as
    text, a blank one leaving the cell empty."""

    true: str
    false: str


class ExportCell(_Strict):
    """A cell an Excel workbook of cells holds: the value of a one-row table's column, by
    ``table`` and ``column``, in the cell at ``cell`` (an address such as ``B3``) of the
    sheet named ``sheet``, and its ``label``, or the column's name while that is blank, in
    the cell at ``label_cell`` of that sheet; where the value is empty, its ``empty_text``
    in its place. The addresses and the name are the form's as
    typed: their problems are the view's to show and the export's to refuse
    (:mod:`haute._workbench_export`)."""

    table: str
    column: str
    sheet: str
    cell: str
    #: Where its label is written, an address such as ``A3``; blank for none.
    label_cell: str
    #: The text written there; blank for the column's name.
    label: str = ""
    #: The text written in place of an empty value; blank to leave the cell empty.
    empty_text: str = ""
    #: The text a True/false column is written as; None for TRUE and FALSE.
    true_false: TrueFalseText | None = None


class ExportColumnText(_Strict):
    """The texts of its own one of a block's columns has, by the column's name: its
    ``label``, which heads it in place of what the block's ``header`` gives it, and its
    ``empty_text``, written in place of an empty value; each blank for none."""

    column: str
    label: str = ""
    empty_text: str = ""


class ExportBlock(_Strict):
    """A table's rows an Excel workbook of cells holds as a block: the chosen ``columns`` of
    the table ``table``, by name in the order chosen, rightward from the cell at ``cell``
    (an address such as ``A12``) of the sheet named ``sheet``, the block's top-left corner,
    under a ``header`` of their labels or their names, or none, and a row for each of the
    table's rows in the quote, a column with texts of its own headed and written as its
    ``column_texts`` entry says. Its names and address are the form's as typed: their
    problems are the view's to show and the export's to refuse
    (:mod:`haute._workbench_export`)."""

    table: str
    columns: list[str]
    sheet: str
    cell: str
    header: ExportHeader
    #: The text each of its True/false columns is written as; None for TRUE and FALSE.
    true_false: TrueFalseText | None = None
    #: Its columns' own texts, one entry for each column that has any.
    column_texts: list[ExportColumnText] = Field(default_factory=list)


class ExcelCellsExport(_Strict):
    """An Excel workbook Haute makes holding chosen fields, each in a cell of a sheet, and
    chosen tables, each a block of its rows from a cell, under a file name made as a
    ``_FileExport``'s is. Its cells and blocks say what it writes, so the Export exports no
    tables."""

    format: Literal["excel_cells"]
    file_name: str
    #: ``formatted`` writes a number in its column's format, as the sheets show it; ``raw``
    #: as it is, in Excel's General format, for a system that reads the workbook.
    values: ExportValues = "formatted"
    #: How each date is shown, whether ``values`` is ``raw`` or ``formatted``.
    dates: ExportDates = "yyyy-mm-dd"
    #: Whether each date is written as text, as ``dates`` shows it, rather than as a date.
    dates_as_text: bool = False
    #: In the order chosen; a column may be written into more than one cell.
    cells: list[ExportCell]
    #: In the order chosen; a table may be written as more than one block.
    blocks: list[ExportBlock]


ExportTarget = Annotated[CsvExport | ExcelExport | ExcelCellsExport, Field(discriminator="format")]


class ExportWidget(_Placed):
    """An Export: a button an underwriter presses to take the quote's tables out to a file;
    a saved quote is in the store's database already. It shows no schema columns and takes
    nothing typed. Only an Excel workbook of cells runs yet, in Preview and on a quote in the
    underwriter app; every other is drawn disabled where the sheets are used."""

    type: Literal["export"]
    #: The text on the button.
    label: str
    show_when: ShowWhen = Field(default_factory=ShowWhen)
    target: ExportTarget
    #: The tables it exports, by name, in the order chosen.
    tables: list[str]

    @model_validator(mode="after")
    def _exports_each_table_once(self) -> ExportWidget:
        _check_once(self.id, "tables", self.tables)
        if isinstance(self.target, ExcelCellsExport) and self.tables:
            raise ValueError(f"widget {self.id} writes cells, so it exports no tables")
        return self

    @model_validator(mode="after")
    def _texts_of_its_blocks_columns(self) -> ExportWidget:
        if isinstance(self.target, ExcelCellsExport):
            for block in self.target.blocks:
                _check_column_texts(self.id, block)
        return self


Widget = Annotated[
    TableInputWidget
    | CollectionWidget
    | ChartWidget
    | HeadingWidget
    | TextBoxWidget
    | ImportWidget
    | ExportWidget,
    Field(discriminator="type"),
]


class Section(_Strict):
    """A section of a sheet: a strip across the sheet's whole width, ``height`` pixels tall,
    under the sections before it; when it shows; whether the underwriter can close it to a
    bar naming it; and its widgets, each placed freely inside it. Closing it changes only
    what the sheets draw, never what is priced."""

    id: str
    #: The builder's name for it; what an underwriter reads at its top is a Heading in it,
    #: or, while it collapses, this on its bar.
    title: str
    height: int = Field(gt=0)
    show_when: ShowWhen = Field(default_factory=ShowWhen)
    collapse: SectionCollapse = "never"
    #: After its title on its bar while it collapses; empty for none.
    description: str = ""
    widgets: list[Widget] = Field(default_factory=list)

    @model_validator(mode="after")
    def _holds_its_widgets(self) -> Section:
        for widget in self.widgets:
            if widget.y + widget.h > self.height:
                raise ValueError(
                    f"widget {widget.id} reaches {widget.y + widget.h}px down, below the "
                    f"section's height of {self.height}px"
                )
        return self


class Page(_Strict):
    """A sheet: ``width`` pixels wide, when it shows, and its sections, stacked one under
    the next."""

    id: str
    title: str
    width: int = Field(gt=0)
    show_when: ShowWhen = Field(default_factory=ShowWhen)
    sections: list[Section] = Field(min_length=1)

    @model_validator(mode="after")
    def _holds_its_widgets(self) -> Page:
        for section in self.sections:
            for widget in section.widgets:
                if widget.x + widget.w > self.width:
                    raise ValueError(
                        f"widget {widget.id} reaches {widget.x + widget.w}px across, past the "
                        f"sheet's width of {self.width}px"
                    )
        return self


class OptionsSource(_Strict):
    """A column of a CSV in the pipeline's ``files/params/`` folder: the file by its name in
    that folder, and the column by its name in the file's header."""

    file: str
    column: str


class SchemaColumn(_Strict):
    #: What identifies it in its table, no two there differing only in case (READ-23).
    name: str
    type: ColumnType = "str"
    #: What widgets call it; empty means the name, made readable.
    label: str = ""
    #: The group it is in, a name it shares with the columns grouped with it; empty for none.
    group: str = ""
    # The rules an input column's value must meet; an output column takes `required` alone,
    # which marking a quote final checks, and ignores the rest.
    required: bool = False
    min: float | None = None
    max: float | None = None
    options: list[str] = Field(default_factory=list)
    #: Where ``options`` were read from: a params file's column, its distinct values copied
    #: in when picked or refreshed, and read again when the underwriter app is built. None
    #: while they are typed.
    options_source: OptionsSource | None = None
    #: Whether it is a validation: a True/false output the pipeline fills, true where the
    #: quote passes, which a quote must hold true to be marked final
    #: (``haute._workbench_checks``). It takes no ``required``, which it is already.
    validation: bool = False
    #: What an underwriter is told while the validation fails; empty for none. Only a
    #: validation holds one.
    validation_message: str = ""
    #: How the table's index gets its values, which marks the column as its index; None for
    #: any other column. The index is the key of a many-row table's rows after the quote's
    #: identity, an Integer or Text. An index of ``values`` gives the table a row for each of
    #: ``options``, in their order, each holding its value here
    #: (``haute._workbench_tables.preset_rows``).
    index: IndexKind | None = None
    #: Shown beside its label when the pointer rests on it; empty shows nothing.
    help: str = ""
    #: What an empty input cell shows, in place of the blank.
    placeholder: str = ""
    #: What a new quote starts with in it, as if typed: text, or a tick; empty, or an
    #: unticked box, for none. Only a one-row input table's columns start a quote with one.
    default_value: Cell = ""
    #: What a cancellation starts with in the ``fee`` of ``transaction_details``, whose
    #: ``default_value`` is an MTA's; no other column holds one.
    cancellation_default: Cell = ""
    # How a number shows wherever the sheets show it, as an Explore pivot's values show:
    # a percent is the value times 100, a currency's sign before it. ``general`` with no
    # decimal places leaves an input as typed and an output as the data preview shows a
    # value. Columns of other types ignore them.
    number_format: ColumnFormat = "general"
    decimal_places: int | None = Field(default=None, ge=0, le=PIVOT_DECIMAL_PLACES_MAX)
    use_grouping: bool = True


class SchemaTable(_Strict):
    """A table of the schema: its inputs, which an underwriter types and the pricing engine
    is sent, and its outputs, which pricing fills, either or both. An equipment schedule's
    items and each item's premium are one table, its outputs filled on the rows typed."""

    #: What identifies it in the form, no two differing only in case (READ-23).
    name: str
    #: One row per quote, such as policy details, or many, such as an equipment schedule.
    rows: Literal["one", "many"] = "one"
    inputs: list[SchemaColumn] = Field(default_factory=list)
    outputs: list[SchemaColumn] = Field(default_factory=list)

    @property
    def columns(self) -> list[SchemaColumn]:
        """Its inputs, then its outputs: what a reader of every column takes."""
        return [*self.inputs, *self.outputs]

    @property
    def own_inputs(self) -> list[SchemaColumn]:
        """Its inputs but the quote's identity Haute gives it."""
        return _without_identity(self.name, self.inputs)

    @property
    def own_outputs(self) -> list[SchemaColumn]:
        """Its outputs but the quote's identity Haute gives it."""
        return _without_identity(self.name, self.outputs)

    @property
    def typed_inputs(self) -> list[SchemaColumn]:
        """Its own inputs but the index: what an underwriter types into it beside the rows'
        keys, which decides whether it is an input table, whatever the index's kind."""
        return [column for column in self.own_inputs if not column.index]

    @property
    def priced_outputs(self) -> list[SchemaColumn]:
        """Its own outputs but the index: what pricing fills."""
        return [column for column in self.own_outputs if not column.index]

    @property
    def has_inputs(self) -> bool:
        """Whether it is an input table: it holds an input an underwriter types."""
        return bool(self.typed_inputs)

    @property
    def has_outputs(self) -> bool:
        """Whether it is an output table: it holds an output pricing fills. The index of a
        table of outputs alone makes no table an output table."""
        return bool(self.priced_outputs)

    @property
    def outputs_alone(self) -> bool:
        """Whether it is a table of outputs alone: it holds an output pricing fills and no
        input an underwriter types, so its index is among its outputs."""
        return self.has_outputs and not self.has_inputs

    def priced_inputs(self, kind: TransactionType | None = None) -> list[SchemaColumn]:
        """Its inputs that pricing fills all the same on an entry of *kind*, or on any while None,
        which its answer holds beside the outputs: the fee of Haute's ``transaction_details``, on
        a new quote (:func:`haute._workbench_transaction.priced_on`)."""
        if self.name != TRANSACTION_NAME or FEE not in priced_on(kind or "quote"):
            return []
        return [column for column in self.inputs if column.name == FEE]

    @property
    def index(self) -> SchemaColumn | None:
        """Its index, the column keying its rows within a quote, which every many-row table
        has: among its outputs while it is a table of outputs alone, else among its inputs.
        None for a one-row table."""
        return next((column for column in self.columns if column.index), None)

    def is_output(self, column: str) -> bool:
        """Whether its column of that name is one of its outputs."""
        return any(held.name == column for held in self.outputs)

    @model_validator(mode="after")
    def _check_keys(self) -> SchemaTable:
        """A table's key is the quote's identity and, in a many-row table, its index: every
        many-row table has exactly one, among its outputs while it is a table of outputs
        alone and among its inputs otherwise, an Integer or Text that holds only what its
        kind takes."""
        indexes = [column for column in self.columns if column.index]
        if self.rows == "one":
            for column in indexes:
                raise ValueError(
                    f"{self.name}.{column.name} is an index, which only a many-row table has"
                )
        elif len(indexes) != 1:
            raise ValueError(f"{self.name} has many rows, so it needs one index")
        for column in indexes:
            if self.is_output(column.name) and not self.outputs_alone:
                raise ValueError(
                    f"{self.name}.{column.name} is an index among the outputs, which only a "
                    "table of outputs alone holds its index among"
                )
            if not self.is_output(column.name) and self.outputs_alone:
                raise ValueError(
                    f"{self.name}.{column.name} is an index among the inputs of a table of "
                    "outputs alone, whose index is among its outputs"
                )
            _check_index(f"{self.name}.{column.name}", column)
        return self

    @model_validator(mode="after")
    def _check_cancellation_default(self) -> SchemaTable:
        """Only the fee of Haute's ``transaction_details``, typed on MTAs and on cancellations
        alike, holds a default for each."""
        for column in self.columns:
            fee = self.name == TRANSACTION_NAME and column.name == FEE
            if column.cancellation_default not in ("", False) and not fee:
                raise ValueError(
                    f"{self.name}.{column.name} holds a default for cancellations, which only "
                    f"{TRANSACTION_NAME}.{FEE} takes"
                )
        return self

    @model_validator(mode="after")
    def _check_validations(self) -> SchemaTable:
        """A validation is a True/false output, never required as well, and only a
        validation holds a validation's message."""
        for column in self.columns:
            where = f"{self.name}.{column.name}"
            if not column.validation:
                if column.validation_message:
                    raise ValueError(f"{where} holds a validation's message and is no validation")
                continue
            if column.type != "bool" or not self.is_output(column.name):
                raise ValueError(f"{where} is a validation, which only a True/false output can be")
            if column.required:
                raise ValueError(
                    f"{where} is a validation, which takes no required: it must hold true"
                )
        return self


def _check_index(where: str, column: SchemaColumn) -> None:
    """Refuse an index that is not an Integer or Text, or that holds what its kind does not
    take: it is always filled, so it takes no Required, range or default; only a typed one
    shows a placeholder, and only one of values holds allowed values, which give its rows."""
    if column.type not in ("int", "str"):
        raise ValueError(f"{where} is the index, an Integer or Text")
    held = [
        name
        for name, given in (
            ("required", column.required),
            ("a range", column.min is not None or column.max is not None),
            ("a default", column.default_value not in ("", False)),
        )
        if given
    ]
    if held:
        raise ValueError(f"{where} is the index, which takes no {', '.join(held)}")
    if column.placeholder and column.index != "typed":
        raise ValueError(f"{where} is an index nobody types, so it shows no placeholder")
    if column.index != "values":
        if column.options or column.options_source is not None:
            raise ValueError(
                f"{where} is an index without a row for each value, so it takes no allowed values"
            )
        return
    if column.options_source is None or not column.options:
        raise ValueError(
            f"{where} gives a row for each value, so it needs allowed values from a params file"
        )
    if column.type == "str":
        for value in column.options:
            if limit := index_text_limit(value):
                raise ValueError(
                    f"{where}'s allowed value {value[:40]!r} is longer than {limit}, "
                    "the longest a Text index holds: correct the params file"
                )


class ReferenceFormat(_Strict):
    """How the project keys new references. The column type follows this choice."""

    type: Literal["str", "int"] = "str"
    alphanumeric: Annotated[bool, Strict()] = False
    digits: Annotated[int, Strict(), Field(ge=1, le=19)] | None = None

    @model_validator(mode="after")
    def _compatible(self) -> ReferenceFormat:
        if self.type == "str" and self.digits is not None:
            raise ValueError("Only Integer references take a digit count")
        if self.type == "int" and self.alphanumeric:
            raise ValueError("Only String references take the alphanumeric rule")
        return self

    def problem(self, value: str) -> str | None:
        """A new, trimmed reference's additional restriction, if it fails one."""
        if self.type == "int":
            if not value.isascii() or not value.isdecimal():
                return "Use digits 0-9 only."
            if len(value) > 1 and value.startswith("0"):
                return "An Integer reference cannot start with zero."
            if self.digits is not None and len(value) != self.digits:
                return f"Use exactly {self.digits} digit{'s' if self.digits != 1 else ''}."
            if len(value) > 19 or (len(value) == 19 and value > str(2**63 - 1)):
                return "The largest Integer reference is 9223372036854775807."
        elif self.alphanumeric and not (value.isascii() and value.isalnum()):
            return "Use letters A-Z, a-z and digits 0-9 only."
        return None


def _raw_format(schema: dict[str, Any]) -> ReferenceFormat:
    return ReferenceFormat.model_validate(schema.get("reference_format", {}))


class FormSchema(_Strict):
    """The data the sheets work with: tables of named, typed columns."""

    tables: list[SchemaTable] = Field(default_factory=list)
    reference_format: ReferenceFormat = Field(
        default_factory=ReferenceFormat, exclude_if=lambda rule: rule == ReferenceFormat()
    )

    @property
    def reference(self) -> str:
        """The name the form gives the quote's reference: ``quote_details``' first column's,
        whatever it is, and ``quote_reference`` while the schema holds no ``quote_details``.
        Every other table leads with a column of this name."""
        for table in self.tables:
            if table.name == QUOTE_DETAILS_NAME and table.inputs:
                return table.inputs[0].name
        return DEFAULT_REFERENCE


#: When cover ends on a policy's expiry date: as that day ends, so that it is the last one
#: covered, or as it starts, so that the day before it is.
CoverEnds = Literal["end_of_day", "start_of_day"]

#: For how many days after it is bound a quote can be amended, 0 for none: any later change of
#: the policy is an MTA. What a form starts with.
AmendDays = Annotated[int, Strict(), Field(ge=0, le=DAYS_MAX)]
AMEND_DAYS = 30


class Theme(_Strict):
    """The sheets' colours, wherever they show, each the editor's own while None."""

    #: The sheet behind its sections.
    sheet_color: Colour | None = None
    #: Framed components' background and their borders: frames, rules, gridlines and boxes.
    background_color: Colour | None = None
    border_color: Colour | None = None
    #: The text of Headings and of components' titles, labels and values.
    font_color: Colour | None = None
    #: The fill of input cells and boxes, and of output cells and boxes.
    input_cell_color: Colour | None = None
    output_cell_color: Colour | None = None


#: The key a request holds the version of the policy it changes under, beside its tables:
#: a name no table can take, as the quote store keeps those starting ``haute_``.
PREVIOUS_KEY = "haute_previous"
#: The key what a quote charges is under in a test quote's answer, beside its tables.
CHARGE_KEY = "haute_charge"
#: What a sample that cannot be priced holds as a Workbench Input is given it, and nothing else: why
#: it cannot, for whatever runs the pipeline on it to say.
REFUSED_KEY = "haute_refused"


def _iso_day(value: object) -> object:
    """A day as JSON holds it, its ISO text; a number is no day."""
    return date.fromisoformat(value) if isinstance(value, str) else value


#: A day in a file or a request: a date, or its ISO text alone, which is what a browser reads.
Day = Annotated[
    date,
    Strict(),
    BeforeValidator(_iso_day),
    WithJsonSchema({"type": "string", "maxLength": len("2026-01-01")}),
]


class TermEntry(_Strict):
    """What a policy's term has been charged for one bound or actioned entry of it, as a request's
    :data:`PREVIOUS_KEY` holds it: what the entry charged from its own day on, with what an MTA
    made since and dated before it has moved that by."""

    model_config = ConfigDict(extra="forbid", serialize_by_alias=True, validate_by_name=True)

    option: int
    #: The day it took effect, as ISO text: the inception on a new quote or a renewal.
    effective: Day = Field(alias="from")
    #: The policy's full-term premium on that day before an MTA and after it: only to be shown,
    #: and None where that is not known.
    full_term_before: float | None = None
    full_term_after: float | None = None
    #: Of the premium and in fees; None for both where its amounts do not count.
    premium_charged: float | None = None
    fee_charged: float | None = None

    @model_validator(mode="after")
    def _holds_both_or_neither(self) -> TermEntry:
        if (self.premium_charged is None) != (self.fee_charged is None):
            raise ValueError(
                "holds premium_charged and fee_charged together, or neither where its amounts do "
                "not count"
            )
        return self


class PreviousVersion(_Strict):
    """The version of the policy an MTA or a cancellation changes, as a request's
    :data:`PREVIOUS_KEY` holds it for ``haute._workbench_change``, which alone reads it: its
    inputs, each table's under its name, an object for a one-row table and a list for a many-row
    one; and what each bound and actioned entry of its term charged, in the order they were made.
    The editor carries it, so a whole number past 2^53, which a browser would round, is its text,
    and :func:`haute._workbench_tables.version_in_request` reads it back."""

    model_config = ConfigDict(extra="forbid", serialize_by_alias=True)

    inputs: dict[str, Any]
    charges: list[TermEntry]

    @field_validator("inputs")
    @classmethod
    def _holds_what_a_browser_keeps(cls, value: dict[str, Any]) -> Any:
        return to_json_safe(value)


class MadeVersion(_Strict):
    """The policy as one bound or actioned entry of its term left it, as a request's
    :data:`PREVIOUS_KEY` holds it for an MTA dated before one of them."""

    model_config = ConfigDict(extra="forbid", serialize_by_alias=True, validate_by_name=True)

    option: int
    #: The day it took effect, as ISO text: the inception on a new quote or a renewal.
    effective: Day = Field(alias="from")
    #: Its premium is the one typed over what was worked out, which no MTA made since moves.
    overridden: bool
    inputs: dict[str, Any]


class ChangedVersion(PreviousVersion):
    """The version of the policy a change is priced on, as its request holds it: with every version
    of the term, the one it changes the last, in the order they were made, where it is an MTA dated
    before one of them, which is priced on each (``haute._workbench_change``)."""

    versions: list[MadeVersion] = Field(default_factory=list)


class HeldSample(_Strict):
    """The sample the workbench view holds, saved or not: its values by table, and the
    version it changes when it is an MTA or a cancellation."""

    values: dict[str, list[dict[str, Cell]]]
    previous: PreviousVersion | None


class FormSpec(_Strict):
    """The form: what the workbench edits and its ``workbench/`` folder stores."""

    model_config = ConfigDict(extra="forbid", serialize_by_alias=True)

    version: Literal[1] = 1
    name: str
    theme: Theme = Field(default_factory=Theme)
    #: When cover ends on every policy's expiry date.
    cover_ends: CoverEnds = "end_of_day"
    #: For how many days after it is bound every quote can be amended.
    amend_days: AmendDays = AMEND_DAYS
    #: ``schema`` in the file; ``BaseModel`` already has a ``schema`` attribute.
    data_schema: FormSchema = Field(default_factory=FormSchema, alias="schema")
    pages: list[Page] = Field(min_length=1)
    #: The sample quote typed while building: rows by schema table name, each keyed by
    #: column name, each value as typed (text, or a tick). The Workbench Input's previews run on it.
    #: Held as typed, strictly: a number or a null for a cell is not a form the view writes.
    sample: dict[str, list[dict[str, Cell]]] = Field(default_factory=dict)
    #: The version of the policy the sample changes, while it is an MTA or a cancellation.
    previous: PreviousVersion | None = None

    def last_day(self, expiry: date) -> date:
        """The last day covered by a policy that expires on *expiry*, by :attr:`cover_ends`: that
        day, or the one before it. The view holds the same: ``lastDay`` in
        ``frontend/src/utils/quoteIdentity.ts``, held to one set of examples with this."""
        if self.cover_ends == "end_of_day" or expiry == date.min:
            return expiry
        return expiry - timedelta(days=1)

    def first_day_after(self, expiry: date) -> date:
        """The first day a policy that expires on *expiry* does not cover, the earliest its next
        term begins."""
        last = self.last_day(expiry)
        return last if last == date.max else last + timedelta(days=1)

    @model_validator(mode="before")
    @classmethod
    def _gives_each_part_an_id(cls, data: Any) -> Any:
        """A sheet, a section and a component read from a file or a release hold no id: each
        is given one from what identifies it, its sheet's file name, its section's title and
        its name, so the editor can select and move it. An id a part holds, one
        the editor made, is kept. The caller's data is left as it was."""
        pages = data.get("pages") if isinstance(data, dict) else None
        if not isinstance(pages, list) or all(
            isinstance(page, dict) and "id" in page for page in pages
        ):
            return data
        given: list[Any] = []
        for page in pages:
            if not isinstance(page, dict):
                given.append(page)
                continue
            page_id = page.get("id") or sheet_name(str(page.get("title", "")))
            sections: list[Any] = []
            for section in page.get("sections") or []:
                if not isinstance(section, dict):
                    sections.append(section)
                    continue
                section_id = section.get("id") or f"{page_id}/{section.get('title', '')}"
                widgets = [
                    {**widget, "id": f"{section_id}/{widget.get('name')}"}
                    if isinstance(widget, dict) and "id" not in widget
                    else widget
                    for widget in section.get("widgets") or []
                ]
                sections.append({**section, "id": section_id, "widgets": widgets})
            given.append({**page, "id": page_id, "sections": sections})
        return {**data, "pages": given}

    @model_validator(mode="before")
    @classmethod
    def _brings_quote_details_up_to_date(cls, data: Any) -> Any:
        """A form saved by an earlier Haute holds ``quote_details`` with the columns it had
        then, which are brought to today's: one Haute makes no more
        (``QUOTE_DETAILS_RETIRED``) is dropped, those it holds keep what the project gave
        them, the missing ones are added, the quote's reference under the name the form
        gives it (:func:`raw_reference`), and all of them take today's order. A column of
        another name, or one retyped, stays for the form's check to refuse. The caller's
        data is left as it was."""
        schema = data.get("schema") if isinstance(data, dict) else None
        if not isinstance(schema, dict) or not isinstance(schema.get("tables"), list):
            return data
        tables = schema["tables"]
        today = details_columns(raw_reference(tables), _raw_format(schema).type)
        for index, table in enumerate(tables):
            if not isinstance(table, dict) or table.get("name") != QUOTE_DETAILS_NAME:
                continue
            columns = table.get("inputs", [])
            if not isinstance(columns, list) or not all(
                isinstance(column, dict) for column in columns
            ):
                return data
            kept = [column for column in columns if column.get("name") not in QUOTE_DETAILS_RETIRED]
            names = [column.get("name") for column in kept]
            if len(set(names)) != len(names):
                # Two columns under one name are the form's check to refuse.
                return data
            held = {column.get("name"): column for column in kept}
            known = [
                held.get(name, {"name": name, "type": column_type}) for name, column_type in today
            ]
            named = {name for name, _ in today}
            others = [column for column in kept if column.get("name") not in named]
            upgraded = {**table, "inputs": [*known, *others]}
            return {
                **data,
                "schema": {**schema, "tables": [*tables[:index], upgraded, *tables[index + 1 :]]},
            }
        return data

    @model_validator(mode="before")
    @classmethod
    def _gives_every_table_the_quote_identity(cls, data: Any) -> Any:
        """Every table but ``quote_details`` leads its first block with the quote's identity
        (:func:`identity_columns`), the reference under the name the form gives it
        (:func:`raw_reference`): its inputs, or its outputs while its inputs hold none of
        its own. The identity as Haute makes it at the head of either block is taken from
        there and given at that head, so an edit that gave a table its first input or took
        its last moves it. A table with a column of its own under either name is left
        without it: the clash is the project's to resolve (:func:`identity_clashes`). The
        caller's data is left as it was."""
        schema = data.get("schema") if isinstance(data, dict) else None
        if not isinstance(schema, dict) or not isinstance(schema.get("tables"), list):
            return data
        shape = identity_columns(raw_reference(schema["tables"]), _raw_format(schema).type)
        made = tuple(SchemaColumn(name=name, type=kind) for name, kind in shape)
        names = {name for name, _ in shape}
        held: list[Any] = []
        for table in schema["tables"]:
            blocks = (
                (table.get("inputs", []), table.get("outputs", []))
                if isinstance(table, dict)
                else None
            )
            if (
                blocks is None
                or not all(isinstance(block, list) for block in blocks)
                or table.get("name") == QUOTE_DETAILS_NAME
            ):
                held.append(table)
                continue
            inputs, outputs = (_without_raw_identity(block, made) for block in blocks)
            if any(
                isinstance(column, dict) and column.get("name") in names
                for column in [*inputs, *outputs]
            ):
                held.append({**table, "inputs": inputs, "outputs": outputs})
                continue
            identity = [{"name": name, "type": kind} for name, kind in shape]
            if inputs or not outputs:
                held.append({**table, "inputs": [*identity, *inputs], "outputs": outputs})
            else:
                held.append({**table, "inputs": inputs, "outputs": [*identity, *outputs]})
        return {**data, "schema": {**schema, "tables": held}}

    @model_validator(mode="before")
    @classmethod
    def _holds_what_each_entry_charges(cls, data: Any) -> Any:
        """Every form holding ``quote_details`` holds Haute's ``transaction_details`` after it,
        Haute's columns leading it as the form gives them and the project's own after them
        (:func:`haute._workbench_transaction.raw_transaction`), added to one from before it. The
        quote's identity is given it as to every table
        (:meth:`_gives_every_table_the_quote_identity`), which runs after this, a model's
        before-validators running from the last to the first. The caller's data is left as it
        was."""
        schema = data.get("schema") if isinstance(data, dict) else None
        if not isinstance(schema, dict) or not isinstance(schema.get("tables"), list):
            return data
        tables = schema["tables"]
        named = [table.get("name") if isinstance(table, dict) else None for table in tables]
        if QUOTE_DETAILS_NAME not in named:
            return data
        at = named.index(TRANSACTION_NAME) if TRANSACTION_NAME in named else None
        made = raw_transaction(None if at is None else tables[at], raw_reference(tables))
        if made is None:
            return data
        others = [table for place, table in enumerate(tables) if place != at]
        after = next(
            place
            for place, table in enumerate(others, 1)
            if isinstance(table, dict) and table.get("name") == QUOTE_DETAILS_NAME
        )
        return {**data, "schema": {**schema, "tables": [*others[:after], made, *others[after:]]}}

    @model_validator(mode="after")
    def _keeps_hautes_tables_as_hautes(self) -> FormSpec:
        for table in self.data_schema.tables:
            if table.name == QUOTE_DETAILS_NAME:
                _check_quote_details(table, self.data_schema.reference_format.type)
            if table.name == TRANSACTION_NAME:
                _check_transaction(table, self.reference)
        return self

    @model_validator(mode="after")
    def _names_the_reference_once(self) -> FormSpec:
        """A table read alone is led by the quote's identity when its block starts with a
        bare Text or Integer column and ``quote_option`` (:func:`led_by`). The first can be renamed.
        The form names the reference once, in ``quote_details``. Refuse a table that reads
        so under another name, as a rename carried to some tables and not others leaves one,
        or a column of a table's own named ``quote_option`` after a bare Text or Integer:
        read alone and read with the form, every table then leads with the same column."""
        reference = self.data_schema.reference
        for table in self.data_schema.tables:
            if table.name == QUOTE_DETAILS_NAME:
                continue
            for block in (table.inputs, table.outputs):
                led = led_by(block)
                if led is not None and block[0].type != self.data_schema.reference_format.type:
                    raise ValueError(f"{table.name}.{led} must match the quote reference type")
                if led is not None and led != reference:
                    raise ValueError(
                        f"{table.name} leads with {led} and {QUOTE_OPTION}, the quote's "
                        f"identity under another name: {QUOTE_DETAILS_NAME} names the quote's "
                        f"reference {reference}. Name it {reference} there too, or rename "
                        f"{table.name}.{QUOTE_OPTION} if that column is the table's own"
                    )
        return self

    @property
    def reference(self) -> str:
        """The name the form gives the quote's reference (:attr:`FormSchema.reference`)."""
        return self.data_schema.reference

    @model_validator(mode="after")
    def _gives_each_its_own_id(self) -> FormSpec:
        """Refuse an id given twice: the editor finds, moves and removes a sheet, a section
        or a component by its id, so a block copied by hand or by a merge would be two
        things it takes for one. Tables and columns are known by their names, which the
        folder holds apart (``haute._workbench_folder.folder_name_problems``)."""
        sections = [section for page in self.pages for section in page.sections]
        _check_ids("sheets", [page.id for page in self.pages])
        _check_ids("sections", [section.id for section in sections])
        _check_ids("components", [w.id for section in sections for w in section.widgets])
        return self


def _check_ids(things: str, ids: list[str]) -> None:
    seen: set[str] = set()
    for given in ids:
        if given in seen:
            raise ValueError(f"Two {things} have the id {given!r}: each needs one of its own")
        seen.add(given)


#: Haute's table of a quote's details, by its name, which identifies it (READ-23).
QUOTE_DETAILS_NAME = "quote_details"
#: Haute's own two tables, first in every form.
HAUTE_TABLES = (QUOTE_DETAILS_NAME, TRANSACTION_NAME)
#: Why another table under its name is refused, in the words the view's schema editor uses
#: too (``frontend/src/utils/workbenchForm.ts``).
QUOTE_DETAILS_REFUSAL = (
    f"{QUOTE_DETAILS_NAME} is Haute's own table of a quote's details: name yours otherwise"
)
#: The quote's option, the second column of its identity: its name in every form.
QUOTE_OPTION = "quote_option"
#: The quote's reference's name until the project gives it its own, as one whose quotes are
#: already known by another key does (``policy_number``).
DEFAULT_REFERENCE = "quote_reference"
#: Its columns after the quote's reference, in order: each one's name and type. They are a
#: quote's administration, whatever the company or line of business, and their names are
#: Haute's. The reference is the column before them, under the form's name and type
#: (:func:`details_columns`).
QUOTE_DETAILS_AFTER_REFERENCE: tuple[tuple[str, ColumnType], ...] = (
    (QUOTE_OPTION, "int"),
    ("quote_name", "str"),
    ("insured", "str"),
    ("broker", "str"),
    ("inception_date", "date"),
    ("expiry_date", "date"),
    ("is_renewal", "bool"),
    ("stage", "str"),
    ("assignee", "str"),
    ("archived", "bool"),
    ("created_date", "date"),
    ("created_by", "str"),
    ("modified_date", "date"),
    ("modified_by", "str"),
    ("haute_version", "str"),
    ("validation_passed", "bool"),
)
#: Their names, which the reference takes none of.
QUOTE_DETAILS_FIXED_NAMES: frozenset[str] = frozenset(
    name for name, _ in QUOTE_DETAILS_AFTER_REFERENCE
)
#: The columns an earlier Haute made that it makes no more: a form holding one drops it.
QUOTE_DETAILS_RETIRED: frozenset[str] = frozenset({"valid_until", "currency"})
#: The quote store's own columns in the two tables that hold the reference beside columns
#: of Haute's naming: ``quote_details``' (``haute._quote_store._schema.STORE_COLUMNS``) and
#: ``haute_activity``'s. The reference takes none of their names, whatever its case; a test
#: holds this to the store's tables.
STORE_OWN_NAMES: frozenset[str] = frozenset(
    {
        "quote_version",
        "saved_at",
        "saved_by",
        "priced_release",
        "source_reference",
        "source_option",
        "source_relation",
        "content_version",
        "source_version",
        "term",
        "handover_note",
        "note_by",
        "note_at",
        "change_date",
        "change_from_inception",
        "activity_id",
        "operation_key",
        "occurred_at",
        "actor",
        "action",
        "note",
        "reason",
        "changes",
        "charge",
    }
)
#: The column of ``transaction_details`` that says which of ``TRANSACTION_TYPES`` an entry is.
TRANSACTION_TYPE = "transaction_type"
#: What an entry that changes a policy is called in a message.
CHANGE_NAMES: Mapping[TransactionType, str] = {"mta": "an MTA", "cancellation": "a cancellation"}


@dataclass(frozen=True, slots=True)
class ChangeDetail:
    """A column of ``transaction_details`` that says what a change is."""

    #: The entries an underwriter types it on; on any other it is empty and takes no typing.
    typed_on: frozenset[TransactionType]
    #: Which of ``DETAILS_TYPED`` it takes in the schema.
    rules: frozenset[str]


#: The columns of ``transaction_details`` that say what a change is, by name: who sets each, which
#: ``managed_details`` cannot say as its columns take no typing on any entry, and the rules each
#: takes. Everything that asks which entry types a column asks :func:`typed_on`. The view holds
#: the same (``CHANGE_DETAILS`` in ``frontend/src/utils/entryTyping.ts``).
CHANGE_DETAILS: Mapping[str, ChangeDetail] = {
    "effective_date": ChangeDetail(frozenset({"mta", "cancellation"}), frozenset()),
    "cancellation_reason": ChangeDetail(
        frozenset({"cancellation"}), frozenset({"options", "options_source"})
    ),
    "cancelled_from_inception": ChangeDetail(frozenset({"cancellation"}), frozenset()),
    "rates_basis": ChangeDetail(frozenset({"mta"}), frozenset()),
}
#: The rules a column of quote_details the underwriter types on any quote takes.
DETAILS_TYPED = ("required", "min", "max", "options", "options_source", "default_value")
#: Those of them the fee of ``transaction_details`` takes.
FEE_RULES: frozenset[str] = frozenset({"required", "min", "max", "default_value"})
#: The columns after the reference that the underwriter app sets itself
#: (:func:`managed_details`), ``transaction_details``' two among them.
_MANAGED_AFTER_REFERENCE: frozenset[str] = frozenset(
    {
        QUOTE_OPTION,
        TRANSACTION_TYPE,
        "rating_date",
        "stage",
        "assignee",
        "archived",
        "created_date",
        "created_by",
        "modified_date",
        "modified_by",
        "haute_version",
        "validation_passed",
    }
)
#: The columns of quote_details the app changes over a quote's life: the quote store keeps
#: them, but no request holds them and no frame has a column for them, so changing them never
#: leaves a stored price that its stored inputs no longer give.
QUOTE_DETAILS_STORE_ONLY: frozenset[str] = frozenset(
    {
        "stage",
        "assignee",
        "archived",
        "modified_date",
        "modified_by",
        "haute_version",
        # Read from the price, it is never an input to it.
        "validation_passed",
    }
)
#: The column of quote_details the checks work out (``haute._workbench_checks``). What shows
#: decides which rules are checked, so it never decides what shows: a condition on it does
#: not fit (``haute._workbench_visibility.condition_fits``).
QUOTE_DETAILS_CHECKED = "validation_passed"


def column_label(column: SchemaColumn) -> str:
    """*column*'s label as the sheets label it, which heads it in a block headed by labels:
    its own, else its name made readable as ``readableName`` in the view makes it, each run
    of underscores a space, the ends trimmed and the first character in capitals
    (``sum_insured`` as ``Sum insured``)."""
    if column.label:
        return column.label
    readable = re.sub(r"_+", " ", column.name).strip()
    return readable[:1].upper() + readable[1:]


def details_columns(
    reference: str = DEFAULT_REFERENCE, kind: ColumnType = "str"
) -> tuple[tuple[str, ColumnType], ...]:
    """``quote_details``' columns, in order, each one's name and type: the quote's reference,
    under *reference*, the name the form gives it, then Haute's own."""
    return ((reference, kind), *QUOTE_DETAILS_AFTER_REFERENCE)


def managed_details(reference: str) -> frozenset[str]:
    """The columns of an entry's details (:func:`entry_details`) the underwriter app sets
    itself, whatever a page sends: read only on its sheets, taking no rules, and in every request
    whatever the sheets hide. The quote's reference, under *reference*, is one of them."""
    return _MANAGED_AFTER_REFERENCE | {reference}


#: The two days of ``quote_details`` a policy runs from and to, by name; whether the second is
#: covered itself the form says (:meth:`FormSpec.last_day`).
POLICY_DATES = ("inception_date", "expiry_date")
#: The columns of ``quote_details`` every change of a policy takes from the version it changes.
VERSION_DETAILS = ("quote_name", *POLICY_DATES)
#: The column of ``quote_details`` saying whether the quote renews a policy.
IS_RENEWAL = "is_renewal"


def renewal_details(renews: bool) -> dict[str, bool]:
    """What the app sets of ``quote_details``, whatever a page sends, by whether an entry *renews*,
    as one made with Renew, or from one that was, does: that it is a renewal; and on any other
    nothing, as the underwriter says whether that is one."""
    return {IS_RENEWAL: True} if renews else {}


def entry_details(rows: Mapping[str, Any]) -> dict[str, Any]:
    """What an entry's *rows*, by table name, say of it, by column name: its ``quote_details``
    with the columns of ``transaction_details`` that say what it is over them
    (:data:`haute._workbench_transaction.ENTRY_NAMES`). Every rule that goes by both reads this one
    mapping. Neither the quote's reference nor a column a project adds takes one of their names,
    so none stands for another. A table's row is the row itself or the one row of its list; one of
    neither shape says nothing. The view holds the same: ``entryDetails`` in
    ``frontend/src/utils/quoteIdentity.ts``."""
    details, transaction = (_one_row(rows.get(name)) for name in HAUTE_TABLES)
    return {**details, **{name: transaction[name] for name in ENTRY_NAMES if name in transaction}}


def _one_row(part: object) -> Mapping[str, Any]:
    if isinstance(part, Sequence) and not isinstance(part, str | bytes):
        part = next(iter(part), None)
    return part if isinstance(part, Mapping) else {}


def details_home(name: str) -> str:
    """The table that holds the column *name* of an entry's details (:func:`entry_details`)."""
    return TRANSACTION_NAME if name in ENTRY_NAMES else QUOTE_DETAILS_NAME


def typed_on(table: SchemaTable, name: str) -> frozenset[TransactionType] | None:
    """The entries an underwriter types the column *name* of *table* on, for a column that says
    what a change is or holds what an entry charges: on any other it is empty and takes no typing,
    and one with none is filled by the pipeline or by Haute. None for every other column, which
    says neither. The view holds the same: ``typedOn`` in ``frontend/src/utils/entryTyping.ts``,
    held to one set of examples with this."""
    if table.name != TRANSACTION_NAME:
        return None
    detail = CHANGE_DETAILS.get(name)
    return CHARGE_TYPED_ON.get(name) if detail is None else detail.typed_on


def worked_out(table: SchemaTable, name: str) -> bool:
    """Whether the column *name* of *table* is one Haute works out from the rest, among its
    inputs though nobody types it and no request holds it: ``quote_details``'
    ``validation_passed``, and what an entry charges in ``transaction_details``."""
    if table.name == QUOTE_DETAILS_NAME:
        return name == QUOTE_DETAILS_CHECKED
    return table.name == TRANSACTION_NAME and name in WORKED_OUT


def is_hautes(table: str) -> bool:
    """Whether the table *table* is one of Haute's own two."""
    return table in HAUTE_TABLES


def kept_whole(table: str, column: str) -> bool:
    """Whether *column* of *table* is one of Haute's own, which a quote holds whatever its sheets
    hide: every one of ``quote_details``, and those of ``transaction_details`` the project did
    not add. The view holds the same: ``keptWhole`` in ``frontend/src/utils/entryTyping.ts``."""
    return table == QUOTE_DETAILS_NAME or (table == TRANSACTION_NAME and column in HAUTE_NAMES)


def request_inputs(table: SchemaTable) -> list[SchemaColumn]:
    """The inputs of *table* a request holds: every one but those of ``quote_details`` the quote
    store keeps alone (:data:`QUOTE_DETAILS_STORE_ONLY`) and those Haute works out."""
    if not is_hautes(table.name):
        return table.inputs
    store_only = QUOTE_DETAILS_STORE_ONLY if table.name == QUOTE_DETAILS_NAME else frozenset()
    return [
        column
        for column in table.inputs
        if column.name not in store_only and not worked_out(table, column.name)
    ]


def untyped_inputs(
    schema: FormSchema, transaction_type: TransactionType
) -> frozenset[tuple[str, str]]:
    """The inputs, each a table's name and a column's, that are typed on some entry and not on
    one of *transaction_type*, where each is empty (:func:`typed_on`)."""
    return frozenset(
        (table.name, column.name)
        for table in schema.tables
        for column in table.inputs
        if (entries := typed_on(table, column.name)) and transaction_type not in entries
    )


def locked_inputs(
    schema: FormSchema, transaction_type: TransactionType
) -> frozenset[tuple[str, str]]:
    """The inputs, each a table's name and a column's, that take no typing on an entry of
    *transaction_type* for what it is: those that say what another entry is or charges
    (:func:`typed_on`), and those it takes from the version of the policy it changes, which are
    :data:`VERSION_DETAILS` on an MTA, and on a cancellation every input but those of
    ``transaction_details``, which are its own, the project's among them. The view holds the same:
    ``isLockedInput`` in ``frontend/src/utils/entryTyping.ts``."""

    def locked(table: SchemaTable, column: SchemaColumn) -> bool:
        entries = typed_on(table, column.name)
        if entries is not None:
            return transaction_type not in entries
        if transaction_type == "mta":
            return table.name == QUOTE_DETAILS_NAME and column.name in VERSION_DETAILS
        return transaction_type == "cancellation" and table.name != TRANSACTION_NAME

    return frozenset(
        (table.name, column.name)
        for table in schema.tables
        for column in table.inputs
        if locked(table, column)
    )


def rating_date(details: Mapping[str, Any]) -> str | None:
    """The day, as ISO text, whose rates price the entry whose details (:func:`entry_details`)
    are *details*, as the store, a sheet or a request holds them: the effective date on an MTA at
    the effective date's rates, and the inception date on every other. None while that day is not
    given. The view holds the same: ``ratingDate`` in ``frontend/src/utils/quoteIdentity.ts``."""
    own = (
        entry_type(details.get(TRANSACTION_TYPE)) == "mta"
        and details.get("rates_basis") == EFFECTIVE_RATES
    )
    day = details.get("effective_date" if own else "inception_date")
    return (day.isoformat() if isinstance(day, date) else day) or None


def from_inception(details: Mapping[str, Any]) -> bool:
    """Whether the entry whose details (:func:`entry_details`) are *details*, as the store, a
    sheet or a request holds them, cancels its policy from inception, as though it had never
    begun. The view holds the same: ``fromInception`` in ``frontend/src/utils/quoteIdentity.ts``."""
    cancellation = entry_type(details.get(TRANSACTION_TYPE)) == "cancellation"
    return cancellation and details.get("cancelled_from_inception") is True


def as_dated(details: Mapping[str, Any]) -> dict[str, Any]:
    """*details*, an entry's (:func:`entry_details`), taking effect on the inception date where
    it is a cancellation from inception, whatever date came with it, so the two never
    disagree."""
    if not from_inception(details):
        return dict(details)
    return {**details, "effective_date": details.get("inception_date")}


def entry_type(value: object) -> TransactionType | None:
    """What *value*, a ``transaction_type`` as a request, a sheet or the store holds it, says
    an entry is: ``quote`` when there is none, as a request may leave it out, and None for
    anything that is none of the three."""
    if value is None:
        return "quote"
    return next((kind for kind in TRANSACTION_TYPES if kind == value), None)


def cancels(rows: Mapping[str, Any]) -> bool:
    """Whether a quote's *rows*, by table name, as its sheets, the store or a request holds them,
    are a cancellation's, whose every input but its own of ``transaction_details`` is as the version
    it cancels holds it, whatever its sheets hide, a box unticked or holding nothing as that one
    is."""
    return entry_type(entry_details(rows).get(TRANSACTION_TYPE)) == "cancellation"


def changes_policy(rows: Mapping[str, Any]) -> bool:
    """Whether a quote's *rows*, by table name, as its sheets, the store or a request holds them,
    are those of an MTA or a cancellation, whose sheets say which boxes are unticked, as the
    version of the policy it changes can hold nothing in one."""
    return (entry_type(entry_details(rows).get(TRANSACTION_TYPE)) or "quote") != "quote"


def details_rules(name: str, reference: str) -> frozenset[str]:
    """Which of ``DETAILS_TYPED`` the column *name* of Haute's own two tables takes: none for one
    the app sets, those :data:`CHANGE_DETAILS` names for one saying what a change is, a range,
    Required and a default for the fee and none for any other column of what an entry charges, and
    every one for the rest."""
    if name in managed_details(reference):
        return frozenset()
    change = CHANGE_DETAILS.get(name)
    if change is not None:
        return change.rules
    if name in CHARGE_NAMES:
        return FEE_RULES if name == FEE else frozenset()
    return frozenset(DETAILS_TYPED)


def identity_columns(
    reference: str, kind: ColumnType = "str"
) -> tuple[tuple[str, ColumnType], ...]:
    """The quote's identity at the head of every table but ``quote_details``, each column's
    name and type: the reference under *reference*, as ``quote_details`` names it, and the
    option."""
    return ((reference, kind), (QUOTE_OPTION, "int"))


def identity_names(reference: str) -> frozenset[str]:
    """The identity's two names in a form whose reference is *reference*: what a column of
    a table's own cannot be named."""
    return frozenset({reference, QUOTE_OPTION})


def reference_problem(name: str) -> str | None:
    """Why the quote's reference cannot be named *name*, None when it can: it shares
    ``quote_details`` with Haute's own columns and the store's, ``transaction_details`` with
    Haute's, and ``haute_activity`` with the store's, so it takes none of their names,
    whatever its case, nor the name of a column an earlier Haute's ``quote_details`` held
    (``QUOTE_DETAILS_RETIRED``), which a form drops. What every column's name is held to (an
    identifier, a length a database keeps) is held of it as of any."""
    folded = name.casefold()
    if folded in {held.casefold() for held in QUOTE_DETAILS_FIXED_NAMES}:
        return (
            f"The quote's reference cannot be named {name}: {QUOTE_DETAILS_NAME} holds a "
            "column of that name"
        )
    if folded in HAUTE_NAMES:
        return (
            f"The quote's reference cannot be named {name}: {TRANSACTION_NAME} holds a column of "
            "that name"
        )
    if folded in {held.casefold() for held in QUOTE_DETAILS_RETIRED}:
        return (
            f"The quote's reference cannot be named {name}: {QUOTE_DETAILS_NAME} held a "
            "column of that name in an earlier Haute, which a form drops"
        )
    if folded in {held.casefold() for held in STORE_OWN_NAMES}:
        return (
            f"The quote's reference cannot be named {name}: the quote store keeps a column "
            "of that name beside it"
        )
    return None


def raw_reference(tables: list[Any]) -> str:
    """The name a form's *tables*, as data, give the quote's reference: ``quote_details``'
    first column's when it is none of Haute's own, and ``quote_reference`` for a form that
    holds no ``quote_details`` or one that starts with a column of Haute's, which holds no
    reference yet and is given it under that name. A first column under a name an earlier
    Haute made (``QUOTE_DETAILS_RETIRED``) is the reference's too: an earlier Haute's
    ``quote_details`` led with ``quote_reference``, so the name is read as given and
    refused (:func:`reference_problem`), never taken for an earlier form's and replaced."""
    for table in tables:
        if not isinstance(table, dict) or table.get("name") != QUOTE_DETAILS_NAME:
            continue
        columns = table.get("inputs")
        first = columns[0] if isinstance(columns, list) and columns else None
        name = first.get("name") if isinstance(first, dict) else None
        if isinstance(name, str) and name not in QUOTE_DETAILS_FIXED_NAMES:
            return name
        return DEFAULT_REFERENCE
    return DEFAULT_REFERENCE


class RawIndex(NamedTuple):
    """A table's index as a form's document, as data, has it: the column's name, how it gets its
    values (an :data:`IndexKind`) and its type."""

    name: str
    kind: str
    type: str


def raw_index(table: Mapping[str, Any]) -> RawIndex | None:
    """The index of a form's *table*, as data, None for one without. An index of an earlier form, a
    flag, numbered its rows."""
    columns = [
        column
        for side in ("inputs", "outputs")
        for column in table.get(side) or []
        if isinstance(column, Mapping)
    ]
    index = next((column for column in columns if column.get("index")), None)
    if index is None:
        return None
    kind = index["index"]
    return RawIndex(
        str(index.get("name")),
        kind if isinstance(kind, str) else "numbered",
        str(index.get("type", "str")),
    )


def raw_tables(form: Mapping[str, Any]) -> list[Any]:
    """The tables of a *form*'s document, as data: none for one that holds none."""
    schema = form.get("schema")
    tables = schema.get("tables") if isinstance(schema, Mapping) else None
    return tables if isinstance(tables, list) else []


def quote_details_table(
    reference: str = DEFAULT_REFERENCE, kind: ColumnType = "str"
) -> SchemaTable:
    """Haute's table of a quote's details, as a form holds it when nothing of it is set,
    its reference under *reference*."""
    return SchemaTable(
        name=QUOTE_DETAILS_NAME,
        rows="one",
        inputs=[
            SchemaColumn(name=name, type=column_type)
            for name, column_type in details_columns(reference, kind)
        ],
    )


def _check_quote_details(table: SchemaTable, kind: ColumnType) -> None:
    """Refuse a ``quote_details`` table that is not Haute's: its structure changed, or its
    reference under a name it cannot take. The reference's name is the project's, as are
    the columns' labels, groups, help and placeholders, and the rules and defaults of the
    columns the app does not set."""
    shape = [(column.name, column.type) for column in table.columns]
    reference = shape[0][0] if shape else DEFAULT_REFERENCE
    if (
        table.outputs
        or table.rows != "one"
        or shape != list(details_columns(reference, kind))
        or any(column.index for column in table.columns)
    ):
        raise ValueError(
            f"{QUOTE_DETAILS_NAME} is Haute's: a one-row input table of the quote's "
            f"reference, {'an Integer' if kind == 'int' else 'a Text'}, then the columns "
            f"{', '.join(name for name, _ in QUOTE_DETAILS_AFTER_REFERENCE)}, in that order, "
            "whose structure is not changed"
        )
    problem = reference_problem(reference)
    if problem is not None:
        raise ValueError(problem)
    _check_details_rules(table.name, table.columns, reference)


def _check_details_rules(table: str, columns: Iterable[SchemaColumn], reference: str) -> None:
    """Refuse *columns*, Haute's own that *table* holds, given a rule or a default that the column
    does not take (:func:`details_rules`)."""
    managed = managed_details(reference)
    for column in columns:
        given = {
            "required": column.required,
            "min": column.min is not None,
            "max": column.max is not None,
            "options": bool(column.options)
            and tuple(column.options) != ENTRY_OPTIONS.get(column.name),
            "options_source": column.options_source is not None,
            "default_value": column.default_value not in ("", False),
        }
        refused = [
            name
            for name in DETAILS_TYPED
            if given[name] and name not in details_rules(column.name, reference)
        ]
        if refused:
            raise ValueError(
                f"{table}.{column.name} is set by the underwriter app and takes no rules or default"
                if column.name in managed
                else f"{table}.{column.name} takes no {', '.join(refused)}"
            )


def _check_transaction(table: SchemaTable, reference: str) -> None:
    """Refuse a ``transaction_details`` that is not Haute's: of many rows, or with one of Haute's
    columns retyped, given a rule it does not take or in the other block, or a column of the
    project's own named as another of the table's is, whatever its case. *reference* is the name
    the form gives the quote's reference."""
    if table.rows != "one":
        raise ValueError(
            f"{TRANSACTION_NAME} is Haute's own table of what each quote is and charges, one row "
            "for each: name yours otherwise"
        )
    types: dict[str, str] = {**dict(HAUTE_INPUTS), FULL_TERM_PREMIUM: "float"}
    hautes = [column for column in table.columns if column.name in types]
    for column in hautes:
        if column.type != types[column.name] or column.index or column.validation:
            raise ValueError(
                f"{TRANSACTION_NAME}.{column.name} is Haute's, and what it holds is not changed"
            )
    _check_details_rules(TRANSACTION_NAME, hautes, reference)
    taken = {name.casefold(): name for name in identity_names(reference)}
    for column in (*table.own_inputs, *table.own_outputs):
        folded = column.name.casefold()
        if folded in taken:
            raise ValueError(
                f"{TRANSACTION_NAME} already has a column named {taken[folded]}, so it takes no "
                f"other named {column.name}, whatever its case"
            )
        taken[folded] = column.name


def led_by(block: Sequence[SchemaColumn]) -> str | None:
    """The quote's reference's name when *block* leads with the quote's identity as Haute
    makes it: a Text or Integer column and ``quote_option``, an Integer, neither holding anything
    else. None otherwise: a head column given a label or a rule is the table's own. The
    form holds every table read so to the name ``quote_details`` gives the reference
    (``FormSpec._names_the_reference_once``)."""
    if len(block) < 2:
        return None
    reference, option = block[0], block[1]
    if reference.type not in ("str", "int"):
        return None
    bare = SchemaColumn(name=reference.name, type=reference.type)
    if reference == bare and option == SchemaColumn(name=QUOTE_OPTION, type="int"):
        return reference.name
    return None


def holds_identity(table: SchemaTable) -> bool:
    """Whether *table*'s first block leads with the quote's identity as Haute makes it
    (READ-23, :func:`led_by`): a column of either name anywhere else, or changed, is the
    project's own, a clash (:func:`identity_clashes`)."""
    if table.name == QUOTE_DETAILS_NAME:
        return False
    return any(led_by(block) is not None for block in (table.inputs, table.outputs))


def table_reference(table: SchemaTable) -> str | None:
    """The name *table* holds the quote's reference under: ``quote_details``' first
    column's; the head of another table's first block when it leads with the quote's
    identity; None for a table that leads with none."""
    if table.name == QUOTE_DETAILS_NAME:
        return table.inputs[0].name if table.inputs else None
    return next(
        (led for block in (table.inputs, table.outputs) if (led := led_by(block)) is not None),
        None,
    )


def _without_identity(table: str, block: list[SchemaColumn]) -> list[SchemaColumn]:
    """*block* of the table named *table* without the quote's identity Haute leads it with."""
    if table != QUOTE_DETAILS_NAME and led_by(block) is not None:
        return block[2:]
    return block


def _without_raw_identity(block: list[Any], made: tuple[SchemaColumn, ...]) -> list[Any]:
    """*block*, a table's columns as data, without the quote's identity as Haute makes it,
    *made*, at its head."""
    count = len(made)
    head = block[:count]
    if len(head) == count and all(
        _is_identity_column(column, each) for column, each in zip(head, made, strict=True)
    ):
        return block[count:]
    return block


def _is_identity_column(column: Any, made: SchemaColumn) -> bool:
    if not isinstance(column, dict) or column.get("name") != made.name:
        return False
    try:
        return SchemaColumn.model_validate(column) == made
    except ValueError:
        return False


def identity_clashes(spec: FormSpec) -> list[str]:
    """The tables a column of the project's own keeps from the quote's identity: each such
    column, said with what resolves it. Building the app and deploying refuse while any
    stands; the editor names them among the schema's problems."""
    reference = spec.reference
    names = identity_names(reference)
    return [
        f"{table.name}.{column.name} has a name Haute keeps for the quote's identity in every "
        f"table: rename it, and the table takes {reference} and {QUOTE_OPTION} at the next "
        "save"
        for table in spec.data_schema.tables
        if table.name != QUOTE_DETAILS_NAME and not holds_identity(table)
        for column in table.columns
        if column.name in names
    ]


def transaction_table(reference: str = DEFAULT_REFERENCE, kind: ColumnType = "str") -> SchemaTable:
    """Haute's table of what each quote is and charges, as a form holds it when the project adds
    nothing to it, led by the quote's identity under *reference*."""
    made = raw_transaction(None, reference)
    assert made is not None
    identity = [{"name": name, "type": dtype} for name, dtype in identity_columns(reference, kind)]
    return SchemaTable.model_validate({**made, "inputs": [*identity, *made["inputs"]]})


def with_own_tables(spec: FormSpec) -> FormSpec:
    """*spec* holding Haute's own tables: ``quote_details`` first and ``transaction_details``
    after it, each added when it has none."""
    tables = list(spec.data_schema.tables)
    names = [table.name for table in tables]
    if QUOTE_DETAILS_NAME not in names:
        tables.insert(0, quote_details_table(kind=spec.data_schema.reference_format.type))
        names.insert(0, QUOTE_DETAILS_NAME)
    if TRANSACTION_NAME not in names:
        reference = FormSchema(tables=tables).reference
        tables.insert(
            names.index(QUOTE_DETAILS_NAME) + 1,
            transaction_table(reference, spec.data_schema.reference_format.type),
        )
    if len(tables) == len(spec.data_schema.tables):
        return spec
    return spec.model_copy(
        update={"data_schema": spec.data_schema.model_copy(update={"tables": tables})}
    )


@dataclass(frozen=True, slots=True)
class FormDocument:
    """The form as its folder holds it now, with the folder's revision."""

    spec: FormSpec
    #: The folder's revision: the hash of every file's path and bytes as the read took them.
    revision: str
    #: What reading the folder grew to open it (`_grown_to_hold`), each said; the files are
    #: as they were until the form is saved.
    repairs: tuple[str, ...] = ()


def blank_form(name: str) -> FormSpec:
    """The form a project starts with: one blank sheet holding one section, Haute's own tables
    alone, no sample."""
    section = Section(id="section_0001", title="Section 1", height=BLANK_SECTION_HEIGHT)
    page = Page(id="sheet_0001", title="Sheet 1", width=BLANK_SHEET_WIDTH, sections=[section])
    return with_own_tables(FormSpec(name=name, pages=[page]))


def render_form(spec: FormSpec) -> str:
    """The form as one document's text, as a release ships it and the quote store keeps
    it: every field, defaults included, indented, ending in a newline."""
    # Non-ASCII text as typed, a label or an allowed value, as the node configs keep it. A
    # sheet's, a section's and a component's ids are the editor's, never the release's
    # (READ-24): a release gives them from the sheet's name, the title and the name.
    no_ids = {"__all__": {"id": True}}
    data = spec.model_dump(
        mode="json",
        exclude={
            "pages": {
                "__all__": {
                    "id": True,
                    "sections": {"__all__": {"id": True, "widgets": no_ids}},
                }
            }
        },
    )
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def without_sample(spec: FormSpec) -> FormSpec:
    """*spec* without the quote typed while building, nor the version it changes: what a
    release ships, and what a test quote prices on."""
    return spec.model_copy(update={"sample": {}, "previous": None})


def form_revision(data: bytes) -> str:
    """The revision of a form document holding *data*: its content hash."""
    return content_hash_bytes(data)


#: Each kind of component as the editor names it.
_KINDS = {
    "tableInput": "Table",
    "collection": "Collection",
    "chart": "Chart",
    "heading": "Heading",
    "textBox": "Text Box",
    "import": "Import",
    "export": "Export",
}

#: What names a component of each kind other than by its title.
_NAMED_BY = {"heading": "text", "import": "label", "export": "label"}


def _component_named(widget: dict[str, Any]) -> str:
    """A component as a repair names it: its kind and its title, a Heading's text or a
    button's label."""
    kind = _KINDS.get(str(widget.get("type")), "component")
    said = widget.get(_NAMED_BY.get(str(widget.get("type")), "title"))
    if isinstance(said, str) and said.strip():
        return f'the {kind} "{said.strip()}"'
    return f"an {kind}" if kind[0] in "AEIOU" else f"a {kind}"


def _whole(value: object) -> int | None:
    return value if type(value) is int else None


def _grown_to_hold(parsed: object) -> list[str]:
    """Grow, in *parsed*, each section too short and each sheet too narrow for a component
    in it, as a resize past an edge grows them in the editor, and say what grew: a merge or
    a hand edit can leave a component below its section or past its sheet's width, which
    the form's checks refuse, so the editor that would repair it could not open it. Nothing
    moves. A shape this cannot read, or a size that is no size (0 or less), is left for the
    checks to name."""
    repairs: list[str] = []
    pages = parsed.get("pages") if isinstance(parsed, dict) else None
    for page in pages if isinstance(pages, list) else []:
        if not isinstance(page, dict) or not isinstance(page.get("sections"), list):
            continue
        widest: tuple[int, dict[str, Any]] | None = None
        for section in page["sections"]:
            if not isinstance(section, dict) or not isinstance(section.get("widgets"), list):
                continue
            deepest: tuple[int, dict[str, Any]] | None = None
            for widget in section["widgets"]:
                if not isinstance(widget, dict):
                    continue
                x, y, w, h = (_whole(widget.get(key)) for key in ("x", "y", "w", "h"))
                if y is not None and h is not None and (deepest is None or y + h > deepest[0]):
                    deepest = (y + h, widget)
                if x is not None and w is not None and (widest is None or x + w > widest[0]):
                    widest = (x + w, widget)
            height = _whole(section.get("height"))
            if deepest is not None and height is not None and 0 < height < deepest[0]:
                section["height"] = deepest[0]
                repairs.append(
                    f'Section "{section.get("title")}" grew from {height}px to {deepest[0]}px '
                    f"tall to hold {_component_named(deepest[1])}."
                )
        width = _whole(page.get("width"))
        if widest is not None and width is not None and 0 < width < widest[0]:
            page["width"] = widest[0]
            repairs.append(
                f'Sheet "{page.get("title")}" grew from {width}px to {widest[0]}px wide to '
                f"hold {_component_named(widest[1])}."
            )
    return repairs
