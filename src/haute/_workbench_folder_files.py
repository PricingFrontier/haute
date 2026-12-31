"""The form folder's files as models (specs/workbench): strict, each key in its order, the
keys that say what a thing is required and every other setting defaulted as ``FormSpec``
defaults it, so a file holds only what is set. References are names: a column is
``table.column``, or its bare name where its table is said. The folder module
(``haute._workbench_folder``) reads files into these and writes them from a form.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    Strict,
    Tag,
    TypeAdapter,
    create_model,
    model_validator,
)

from haute._workbench_form import (
    AMEND_DAYS,
    DEFAULT_REFERENCE,
    DETAILS_TYPED,
    PARAMETER_NAME,
    QUOTE_DETAILS_AFTER_REFERENCE,
    AmendDays,
    Cell,
    ChartWidget,
    CollectionWidget,
    ColumnLook,
    ColumnName,
    ConditionTest,
    CountTest,
    CoverEnds,
    CsvExport,
    CsvImport,
    Days,
    ExcelCellsExport,
    ExcelExport,
    ExcelImport,
    ExportWidget,
    HeadingWidget,
    HttpImport,
    ImportWidget,
    Match,
    ReferenceFormat,
    SchemaColumn,
    SectionCollapse,
    SqlImport,
    TableInputWidget,
    TextBoxWidget,
    Theme,
    TotalKind,
    TrueFalseText,
    _condition_kind,
    details_rules,
    managed_details,
    reference_problem,
)
from haute._workbench_transaction import FEE, FULL_TERM_PREMIUM, HAUTE_NAMES, MONEY, SHOWN_AS

#: A table's, a column's or a component's name: an ASCII identifier.
NAME_PATTERN = r"[A-Za-z_][A-Za-z0-9_]*"
#: Where a component sits, which its sheet's file holds, not its own.
PLACEMENT = frozenset({"x", "y", "w", "h"})
#: What a component's file never holds: its id, the editor's; its name, its file's; and
#: where it sits, its sheet's.
NOT_IN_COMPONENT_FILE = PLACEMENT | {"id", "name"}
#: The setting the fee of ``transaction_details`` alone has.
FEE_ALONE = frozenset({"cancellation_default"})
#: The settings an output column cannot have: the rules of what is typed into it. Required
#: is not among them: marking a quote final needs a value in an output column as in an input.
INPUT_ONLY = (
    "min",
    "max",
    "options",
    "options_source",
    "default_value",
)
#: What of ``INPUT_ONLY`` an output takes while it is a table of outputs alone's index of
#: values: the allowed values that give its rows.
INDEX_VALUES_SETTINGS = ("options", "options_source")
#: The settings ``quote_details`` takes on any column; ``DETAILS_TYPED`` are those it takes
#: on some alone (``haute._workbench_form.details_rules``).
DETAILS_ANY = (
    "label",
    "group",
    "help",
    "placeholder",
    "number_format",
    "decimal_places",
    "use_grouping",
)
#: quote_details' columns after the quote's reference, in Haute's order, by name.
DETAILS_FIXED = tuple(name for name, _ in QUOTE_DETAILS_AFTER_REFERENCE)


class _File(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


Name = Annotated[str, Field(pattern=rf"^{NAME_PATTERN}$")]
#: A column as ``table.column``.
Dotted = Annotated[str, Field(pattern=rf"^{NAME_PATTERN}\.{NAME_PATTERN}$")]
_Text = Annotated[str, Strict()]


def _derived(
    name: str,
    source: type[BaseModel],
    *,
    drop: frozenset[str] = frozenset(),
    replace: Mapping[str, Any] | None = None,
    required: frozenset[str] = frozenset(),
) -> type[BaseModel]:
    """A file model holding *source*'s fields in its order but *drop*: a field in *replace*
    takes the annotation and field given, one in *required* loses its default, and every
    other keeps its annotation, default and constraints."""
    fields: dict[str, Any] = {}
    for field_name, info in source.model_fields.items():
        if field_name in drop:
            continue
        if replace is not None and field_name in replace:
            fields[field_name] = replace[field_name]
        elif field_name in required:
            fields[field_name] = (info.annotation, ...)
        else:
            fields[field_name] = (info.annotation, info)
    model: type[BaseModel] = create_model(name, __base__=_File, **fields)
    return model


class ExportCellFile(_File):
    """A cell of an Excel workbook of cells: its column, as ``table.column``, the sheet and
    the address it is written to, and the address its label is written to, blank for none,
    as typed, its label, left out for the column's name, the text written in place of an
    empty value, left out for none, and the text a True/false column is written as, left
    out for TRUE and FALSE."""

    field: Dotted
    sheet: str
    cell: str
    label_cell: str
    label: str = ""
    empty_text: str = ""
    true_false: TrueFalseText | None = None


class ConditionFile(_File):
    """A condition on a one-row table's column, the column, and the field it is tested
    against, as ``table.column``."""

    column: Dotted
    op: ConditionTest
    values: list[_Text] = Field(default_factory=list)
    field: Dotted | None = None
    days: Days = 0


class RowTestFile(_File):
    """A test a row must pass, its column, and the column of the same row it is tested
    against, by their bare names in the condition's table."""

    column: Name
    op: ConditionTest
    values: list[_Text] = Field(default_factory=list)
    field: Name | None = None
    days: Days = 0


class RowsConditionFile(_File):
    table: Name
    rows: Literal["any", "every"]
    where: list[RowTestFile] = Field(min_length=1)


class RowCountFile(_File):
    table: Name
    where: list[RowTestFile]
    op: CountTest
    count: Annotated[int, Strict(), Field(ge=0)]


class RowTotalFile(_File):
    table: Name
    total: TotalKind
    column: Name
    where: list[RowTestFile]
    op: CountTest
    value: _Text


_ONE_CONDITION_FILE = (
    Annotated[ConditionFile, Tag("one")]
    | Annotated[RowsConditionFile, Tag("rows")]
    | Annotated[RowCountFile, Tag("count")]
    | Annotated[RowTotalFile, Tag("total")]
)
SingleConditionFile = Annotated[_ONE_CONDITION_FILE, Discriminator(_condition_kind)]


#: How many of a rule's conditions must hold, as a file writes it (READ-31): ``match`` says
#: all or any, and ``at_least`` a number of them in its place.
_AtLeast = Annotated[int, Strict(), Field(ge=1)]


def _one_match(match: object, at_least: object, where: str) -> None:
    if at_least is not None and match is not None:
        raise ValueError(f"{where} gives both match and at_least: give one of them")


class ConditionGroupFile(_File):
    match: Literal["all", "any"] | None = None
    at_least: _AtLeast | None = None
    conditions: list[SingleConditionFile] = Field(min_length=1)

    @model_validator(mode="after")
    def _match_or_at_least(self) -> ConditionGroupFile:
        _one_match(self.match, self.at_least, "a group")
        if self.match is None and self.at_least is None:
            raise ValueError("a group needs match (all or any) or at_least")
        return self

    @property
    def counted(self) -> Match:
        return self.at_least if self.at_least is not None else self.match or "all"


ShowWhenEntryFile = Annotated[
    _ONE_CONDITION_FILE | Annotated[ConditionGroupFile, Tag("group")],
    Discriminator(_condition_kind),
]


class ShowWhenFile(_File):
    match: Literal["all", "any"] = "all"
    at_least: _AtLeast | None = None
    conditions: list[ShowWhenEntryFile] = Field(default_factory=list)

    @model_validator(mode="after")
    def _match_or_at_least(self) -> ShowWhenFile:
        # A match the file leaves out is all; one it writes, all included, is given.
        given = self.match if "match" in self.model_fields_set else None
        _one_match(given, self.at_least, "a show_when")
        return self

    @property
    def counted(self) -> Match:
        return self.at_least if self.at_least is not None else self.match


_SHOW_WHEN = (ShowWhenFile, Field(default_factory=ShowWhenFile))


class QueryParameterFile(_File):
    name: Annotated[str, Field(pattern=PARAMETER_NAME)]
    column: Dotted


if TYPE_CHECKING:
    # These models are made from the form's own by ``_derived`` as the module loads, which
    # mypy cannot follow: to it each is ``Any``, while pydantic and every reader at run time
    # see the model itself.
    ColumnLookFile = Any
    FieldLookFile = Any
    TableComponentFile = Any
    CollectionComponentFile = Any
    ChartComponentFile = Any
    HeadingComponentFile = Any
    TextBoxComponentFile = Any
    SqlImportFile = Any
    HttpImportFile = Any
    ColumnNameFile = Any
    ImportComponentFile = Any
    ExcelCellsExportFile = Any
    ExportComponentFile = Any
    ComponentFile = Any
    ColumnFile = Any
    QuoteDetailsColumnFile = Any
    TransactionColumnFile = Any
else:
    ColumnLookFile = _derived(
        "ColumnLookFile",
        ColumnLook,
        drop=frozenset({"table"}),
        replace={"column": (Dotted, ...), "show_when": _SHOW_WHEN},
    )
    FieldLookFile = create_model(
        "FieldLookFile",
        __base__=_File,
        field=(Dotted, ...),
        **{
            name: (info.annotation, info)
            for name, info in ColumnLook.model_fields.items()
            if name not in ("table", "column", "show_when")
        },
        show_when=_SHOW_WHEN,
    )
    TableComponentFile = _derived(
        "TableComponentFile",
        TableInputWidget,
        drop=NOT_IN_COMPONENT_FILE | {"column_looks"},
        replace={
            "type": (Literal["table"], ...),
            "fields": (list[Dotted | FieldLookFile], Field(default_factory=list)),
            "show_when": _SHOW_WHEN,
        },
    )
    CollectionComponentFile = _derived(
        "CollectionComponentFile",
        CollectionWidget,
        drop=NOT_IN_COMPONENT_FILE | {"column_looks", "spacers"},
        replace={
            "fields": (list[Dotted | FieldLookFile | None], Field(default_factory=list)),
            "show_when": _SHOW_WHEN,
        },
    )
    ChartComponentFile = _derived(
        "ChartComponentFile",
        ChartWidget,
        drop=NOT_IN_COMPONENT_FILE,
        replace={
            "fields": (list[Dotted], Field(default_factory=list)),
            "show_when": _SHOW_WHEN,
            "category": (Dotted | None, None),
        },
    )
    HeadingComponentFile = _derived(
        "HeadingComponentFile",
        HeadingWidget,
        drop=NOT_IN_COMPONENT_FILE,
        replace={"show_when": _SHOW_WHEN},
    )
    TextBoxComponentFile = _derived(
        "TextBoxComponentFile",
        TextBoxWidget,
        drop=NOT_IN_COMPONENT_FILE,
        replace={
            "fields": (list[Dotted], Field(default_factory=list, max_length=1)),
            "show_when": _SHOW_WHEN,
        },
    )
    SqlImportFile = _derived(
        "SqlImportFile", SqlImport, replace={"parameters": (list[QueryParameterFile], ...)}
    )
    HttpImportFile = _derived(
        "HttpImportFile", HttpImport, replace={"parameters": (list[QueryParameterFile], ...)}
    )
    ColumnNameFile = _derived("ColumnNameFile", ColumnName, replace={"column": (Name, ...)})
    ImportComponentFile = _derived(
        "ImportComponentFile",
        ImportWidget,
        drop=NOT_IN_COMPONENT_FILE,
        replace={
            "show_when": _SHOW_WHEN,
            "source": (
                Annotated[
                    CsvImport | ExcelImport | SqlImportFile | HttpImportFile,
                    Field(discriminator="format"),
                ],
                ...,
            ),
            "table": (Name | None, ...),
            "column_names": (list[ColumnNameFile], ...),
            "lookup": (Dotted | None, None),
        },
    )
    ExcelCellsExportFile = _derived(
        "ExcelCellsExportFile", ExcelCellsExport, replace={"cells": (list[ExportCellFile], ...)}
    )
    ExportComponentFile = _derived(
        "ExportComponentFile",
        ExportWidget,
        drop=NOT_IN_COMPONENT_FILE,
        replace={
            "show_when": _SHOW_WHEN,
            "target": (
                Annotated[
                    CsvExport | ExcelExport | ExcelCellsExportFile,
                    Field(discriminator="format"),
                ],
                ...,
            ),
            "tables": (list[Name], ...),
        },
    )
    ComponentFile = Annotated[
        TableComponentFile
        | CollectionComponentFile
        | ChartComponentFile
        | HeadingComponentFile
        | TextBoxComponentFile
        | ImportComponentFile
        | ExportComponentFile,
        Field(discriminator="type"),
    ]
    # An identifier, as the writer holds it to: `table.column` splits at its one dot.
    ColumnFile = _derived(
        "ColumnFile",
        SchemaColumn,
        drop=FEE_ALONE,
        replace={"name": (Name, ...)},
        required=frozenset({"type"}),
    )
    QuoteDetailsColumnFile = _derived(
        "QuoteDetailsColumnFile",
        SchemaColumn,
        drop=frozenset({"id", "type", "index"}) | FEE_ALONE,
        replace={"name": (Name, ...)},
    )
    TransactionColumnFile = _derived(
        "TransactionColumnFile",
        SchemaColumn,
        drop=frozenset({"type", "index", "validation", "validation_message"}),
        replace={"name": (Name, ...)},
    )


#: A component's file: one of the kinds, told apart by ``type``.
COMPONENT: TypeAdapter[Any] = TypeAdapter(ComponentFile)
#: The models a component's file is read as, one a kind.
COMPONENT_FILES: tuple[type[BaseModel], ...] = (
    TableComponentFile,
    CollectionComponentFile,
    ChartComponentFile,
    HeadingComponentFile,
    TextBoxComponentFile,
    ImportComponentFile,
    ExportComponentFile,
)

_Whole = Annotated[int, Strict()]


class PlacementFile(_File):
    """A component placed in a section: by its name, which names its file, and where it
    sits, in pixels from the section's top-left corner."""

    component: Name
    x: Annotated[_Whole, Field(ge=0)]
    y: Annotated[_Whole, Field(ge=0)]
    w: Annotated[_Whole, Field(gt=0)]
    h: Annotated[_Whole, Field(gt=0)]


class SectionFile(_File):
    """A section, known by its title on its sheet (READ-24), and its components in the
    order they are drawn in where two overlap."""

    title: str
    height: Annotated[_Whole, Field(gt=0)]
    show_when: ShowWhenFile = Field(default_factory=ShowWhenFile)
    collapse: SectionCollapse = "never"
    description: str = ""
    components: list[PlacementFile]


class SheetFile(_File):
    """A sheet, known by its file's name (READ-24)."""

    title: str
    width: Annotated[_Whole, Field(gt=0)]
    show_when: ShowWhenFile = Field(default_factory=ShowWhenFile)
    sections: list[SectionFile] = Field(min_length=1)


class TableFile(_File):
    """A table but its name, which is its index entry: its inputs and its outputs, each
    column named once whatever its case across both, and an output holding no rule but
    Required and no index. The quote's identity, which Haute gives every table, is written in
    none; a column of either name is the project's own, a clash the schema's problems name
    (``haute._workbench_form.identity_clashes``)."""

    rows: Literal["one", "many"]
    inputs: list[ColumnFile] = Field(default_factory=list)
    outputs: list[ColumnFile] = Field(default_factory=list)

    @model_validator(mode="after")
    def _holds_its_own_columns(self) -> TableFile:
        _check_blocks(self.inputs, self.outputs)
        return self


def _check_blocks(inputs: Sequence[ColumnFile], outputs: Sequence[ColumnFile]) -> None:
    """Refuse a table's *inputs* and *outputs* with two columns of one name, or an output holding
    what only an input takes."""
    # A column is known by its name (READ-23): two of one name whatever their case, as a merge
    # can leave them, would give the sheets one of them and not the other, and a database that
    # ignores case one column for both, whichever blocks hold them.
    names: dict[str, str] = {}
    for column in [*inputs, *outputs]:
        folded = column.name.casefold()
        if folded in names:
            raise ValueError(
                f"two columns are named {names[folded]} and {column.name}: each column of "
                "a table needs a name of its own, whatever its case"
            )
        names[folded] = column.name
    for column in outputs:
        held = INDEX_VALUES_SETTINGS if column.index == "values" else ()
        rules = [key for key in INPUT_ONLY if key in column.model_fields_set and key not in held]
        if rules:
            raise ValueError(
                f"{column.name} is an output and holds {', '.join(rules)}, which only an "
                "input takes"
            )


class QuoteDetailsFile(_File):
    """What the project sets on Haute's ``quote_details``: the name it gives the quote's
    reference, written only when it is not ``quote_reference``, and each column it gives
    something, in Haute's order, with what it gives it. The quote's identity is written in
    no other table's file: every table leads with the reference under this name."""

    reference: Name = DEFAULT_REFERENCE
    reference_format: ReferenceFormat = Field(default_factory=ReferenceFormat)
    columns: list[QuoteDetailsColumnFile]

    @model_validator(mode="after")
    def _sets_only_its_own(self) -> QuoteDetailsFile:
        problem = reference_problem(self.reference)
        if problem is not None:
            raise ValueError(problem)
        details = (self.reference, *DETAILS_FIXED)
        names = [column.name for column in self.columns]
        if len(set(names)) != len(names):
            raise ValueError("a column is given twice")
        unknown = [name for name in names if name not in details]
        if unknown:
            raise ValueError(
                f"{', '.join(unknown)} is no column of quote_details: its columns are "
                f"{', '.join(details)}"
            )
        if names != [name for name in details if name in names]:
            raise ValueError("the columns must be in Haute's order")
        _check_rules(self.columns, self.reference)
        return self


def _check_rules(columns: Iterable[QuoteDetailsColumnFile], reference: str) -> None:
    """Refuse *columns*, those of an entry's details that a file sets, holding a rule or a default
    that the column does not take."""
    managed = managed_details(reference)
    for column in columns:
        takes = details_rules(column.name, reference)
        given = [
            key for key in DETAILS_TYPED if key in column.model_fields_set and key not in takes
        ]
        if given:
            set_by = "is set by the underwriter app and " if column.name in managed else ""
            raise ValueError(f"{column.name} {set_by}takes no {', '.join(given)}")


class TransactionFile(_File):
    """What the project sets on Haute's ``transaction_details``, in ``columns``: each of Haute's
    columns it gives something, in Haute's order, with what it gives it; and the columns it adds,
    in ``inputs`` and ``outputs`` as any other table's are."""

    columns: list[TransactionColumnFile] = Field(default_factory=list)
    inputs: list[ColumnFile] = Field(default_factory=list)
    outputs: list[ColumnFile] = Field(default_factory=list)

    @model_validator(mode="after")
    def _sets_only_what_a_column_takes(self) -> TransactionFile:
        names = [column.name for column in self.columns]
        if names != [name for name in HAUTE_NAMES if name in names]:
            raise ValueError(
                f"the columns are given once each, in Haute's order: {', '.join(HAUTE_NAMES)}"
            )
        _check_rules(self.columns, DEFAULT_REFERENCE)
        for column in self.columns:
            given = column.model_fields_set
            if "cancellation_default" in given and column.name != FEE:
                raise ValueError(f"{column.name} takes no cancellation_default, which {FEE} does")
            shown = [key for key in SHOWN_AS if key in given]
            if shown and column.name in MONEY - {FULL_TERM_PREMIUM}:
                raise ValueError(
                    f"{column.name} holds {', '.join(shown)}, which {FULL_TERM_PREMIUM} gives "
                    "every amount"
                )
        for column in (*self.inputs, *self.outputs):
            if column.name in HAUTE_NAMES:
                raise ValueError(
                    f"{column.name} is Haute's: what the project sets on it goes in columns"
                )
        _check_blocks(self.inputs, self.outputs)
        return self


class IndexFile(_File):
    model_config = ConfigDict(extra="forbid", serialize_by_alias=True)

    version: Literal[3]
    name: str
    theme: Theme = Field(default_factory=Theme)
    cover_ends: CoverEnds = "end_of_day"
    amend_days: AmendDays = AMEND_DAYS
    #: ``schema`` in the file; ``BaseModel`` already has a ``schema`` attribute.
    tables: list[Name] = Field(alias="schema")
    sheets: list[Annotated[str, Field(pattern=r"^[a-z0-9]+(?:_[a-z0-9]+)*$", max_length=64)]]


SAMPLE: TypeAdapter[list[dict[str, Cell]]] = TypeAdapter(
    Annotated[list[dict[str, Cell]], Field(min_length=1)]
)
