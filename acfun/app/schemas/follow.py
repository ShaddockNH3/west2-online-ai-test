"""社交关注相关 Schema。"""

from pydantic import BaseModel


class RelationActionData(BaseModel):
    following: bool
