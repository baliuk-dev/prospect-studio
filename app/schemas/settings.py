from pydantic import BaseModel


class UiSettings(BaseModel):
    animations: bool = True

