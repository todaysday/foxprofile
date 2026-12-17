from typing import Annotated, Literal

from pydantic import BaseModel, Field


class NavigateRequest(BaseModel):
    url: str
    wait_until: Literal["load", "domcontentloaded", "networkidle", "commit"] = "load"


class ClickRequest(BaseModel):
    selector: str = Field(
        description="Playwright selector: CSS, text=..., or role=button[name='...']"
    )
    timeout: int = Field(10_000, ge=100, le=120_000)


class TypeRequest(BaseModel):
    selector: str
    text: str = Field(max_length=20_000)
    submit: bool = Field(False, description="Press Enter after typing")
    clear: bool = Field(True, description="Replace the field's value instead of appending")
    timeout: int = Field(10_000, ge=100, le=120_000)


class PressRequest(BaseModel):
    key: str = Field(description="Key name such as Enter, Tab, Escape, Control+A")
    selector: str | None = None


class ClickAtRequest(BaseModel):
    viewer: bool = False
    menu_id: str | None = Field(None, max_length=64)
    option_index: int | None = Field(None, ge=0)
    x: float = Field(ge=0, description="Viewport X in CSS pixels, as on a screenshot")
    y: float = Field(ge=0, description="Viewport Y in CSS pixels, as on a screenshot")


class WheelGestureRequest(BaseModel):
    kind: Literal["wheel"]
    x: float = Field(ge=0, allow_inf_nan=False)
    y: float = Field(ge=0, allow_inf_nan=False)
    delta_x: float = Field(alias="deltaX", allow_inf_nan=False, ge=-10_000, le=10_000)
    delta_y: float = Field(alias="deltaY", allow_inf_nan=False, ge=-10_000, le=10_000)


class DragGestureRequest(BaseModel):
    kind: Literal["drag"]
    x: float = Field(ge=0, allow_inf_nan=False)
    y: float = Field(ge=0, allow_inf_nan=False)
    end_x: float = Field(alias="endX", ge=0, allow_inf_nan=False)
    end_y: float = Field(alias="endY", ge=0, allow_inf_nan=False)


GestureRequest = Annotated[WheelGestureRequest | DragGestureRequest, Field(discriminator="kind")]


class KeyboardTypeRequest(BaseModel):
    text: str = Field(max_length=20_000)


class WaitRequest(BaseModel):
    selector: str
    timeout: int = Field(15_000, ge=100, le=120_000)


class EvaluateRequest(BaseModel):
    script: str = Field(
        max_length=200_000,
        description="JavaScript expression or function body, e.g. document.title",
    )


class TabNewRequest(BaseModel):
    url: str | None = None
