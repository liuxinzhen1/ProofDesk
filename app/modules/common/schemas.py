from math import ceil
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict

T = TypeVar("T")


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class PageResult(ORMModel, Generic[T]):
    page: int
    page_size: int
    total: int
    total_pages: int
    items: list[T]

    @classmethod
    def of(cls, items: list[T], page: int, page_size: int, total: int) -> "PageResult[T]":
        return cls(
            page=page,
            page_size=page_size,
            total=total,
            total_pages=ceil(total / page_size) if page_size else 1,
            items=items,
        )
