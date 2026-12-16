from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
]
Login = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        pattern=r"^[a-zA-Z0-9_.-]{3,40}$",
    ),
]
Password = Annotated[
    str, StringConstraints(min_length=8, max_length=128, pattern=r"\S")
]


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(InputModel):
    login: Login
    password: Password


class Registration(Credentials):
    first_name: Name
    last_name: Name


class PasswordChange(InputModel):
    current_password: Password
    new_password: Password


class Refresh(InputModel):
    refresh_token: Annotated[
        str, StringConstraints(min_length=1, max_length=128)
    ]


class UserView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    login: str
    first_name: str
    last_name: str


class Tokens(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
