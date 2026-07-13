"""OpenAPI specification generation for TurboGears controllers."""

from __future__ import annotations

import inspect
from collections.abc import Iterable
from typing import Any

import yaml

from apispec import APISpec
from apispec.ext.marshmallow import MarshmallowPlugin

HTTP_METHODS_WITH_BODY = {"patch", "post", "put"}
REST_METHODS = {
    "get_all": "get",
    "get_one": "get",
    "post": "post",
    "put": "put",
    "delete": "delete",
    "post_delete": "delete",
}


__all__ = ["get_spec"]


def get_spec(root_controller: Any, prefix: str = "/") -> APISpec:
    """Build the complete OpenAPI specification for a controller tree.

    :param str prefix: Path under which the controller tree is mounted.
    """
    spec = APISpec(
        title="API",
        version="1.0.0",
        openapi_version="3.0.0",
        plugins=[MarshmallowPlugin()],
    )
    spec.components.schema(
        "Error",
        {
            "type": "object",
            "properties": {
                "error": {"type": "string"},
                "errors": {"type": "object"},
            },
        },
    )
    _register_controller(
        spec, root_controller, _join_paths(prefix, "/").rstrip("/") or "/"
    )
    return spec


def _register_controller(
    spec: APISpec,
    controller_instance: Any,
    base_path: str,
    ancestor_ids: set[int] | None = None,
) -> None:
    """Add a controller and its descendants to ``spec`` at ``base_path``."""
    controller_id = id(controller_instance)
    ancestor_ids = set() if ancestor_ids is None else ancestor_ids
    if controller_id in ancestor_ids:
        return

    ancestor_ids.add(controller_id)
    try:
        from tg.controllers import RestController

        is_rest_controller = isinstance(controller_instance, RestController)
        for attr_name, action in _iter_controller_actions(controller_instance):
            if not _is_json_exposed(action):
                continue

            http_method = (
                REST_METHODS.get(attr_name, "get") if is_rest_controller else "get"
            )
            path = _action_path(base_path, attr_name, action, is_rest_controller)
            operation, request_body = _operation_from_action(
                action,
                path,
                attr_name,
                http_method,
                _path_parameter_names(path),
            )
            if request_body:
                operation["requestBody"] = request_body
            spec.path(path=path, operations={http_method: operation})

        for attr_name, subcontroller in _iter_subcontrollers(controller_instance):
            _register_controller(
                spec,
                subcontroller,
                _join_paths(base_path, attr_name),
                ancestor_ids,
            )
    finally:
        ancestor_ids.remove(controller_id)


def _iter_controller_actions(controller_instance: Any) -> Iterable[tuple[str, Any]]:
    seen = set()
    for controller_class in reversed(controller_instance.__class__.mro()):
        for attr_name, raw_attr in controller_class.__dict__.items():
            if attr_name.startswith("_") or attr_name in seen:
                continue
            seen.add(attr_name)
            if callable(raw_attr):
                yield attr_name, getattr(controller_instance, attr_name)


def _iter_subcontrollers(controller_instance: Any) -> Iterable[tuple[str, Any]]:
    from tg.controllers import RestController, TGController

    controller_types = (RestController, TGController)
    seen = set()

    for attr_name, value in vars(controller_instance).items():
        if not attr_name.startswith("_") and isinstance(value, controller_types):
            seen.add(attr_name)
            yield attr_name, value

    for controller_class in controller_instance.__class__.mro():
        for attr_name, value in controller_class.__dict__.items():
            if attr_name.startswith("_") or attr_name in seen:
                continue
            if isinstance(value, controller_types):
                seen.add(attr_name)
                yield attr_name, value


def _is_json_exposed(action: Any) -> bool:
    decoration = getattr(action, "decoration", None)
    if decoration is None:
        return False

    return any(
        engine == "json" or "json" in content_type
        for content_type, (engine, *_rest) in decoration.engines.items()
    ) or any(
        engine == "json" or "json" in content_type
        for content_type, engine, *_rest in decoration.custom_engines.values()
    )


def _action_path(
    base_path: str,
    attr_name: str,
    action: Any,
    is_rest_controller: bool,
) -> str:
    if not is_rest_controller:
        return base_path if attr_name == "index" else _join_paths(base_path, attr_name)

    if attr_name in {"get_all", "post"}:
        return base_path
    if attr_name in {"get_one", "put", "delete", "post_delete"}:
        path_parameter_name = _first_required_parameter_name(action) or "id"
        return f"{base_path}/{{{path_parameter_name}}}"
    return _join_paths(base_path, attr_name)


def _operation_from_action(
    action: Any,
    path: str,
    attr_name: str,
    http_method: str,
    path_parameter_names: set[str],
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    metadata = _docstring_metadata(inspect.getdoc(action))
    parameters, request_body = _parameters_and_request_body(
        action,
        http_method,
        path_parameter_names,
    )

    operation = {
        "operationId": (
            "_".join(
                segment
                for segment in path.strip("/").split("/")
                if not (segment.startswith("{") and segment.endswith("}"))
            )
            or "root"
        )
        + f"_{attr_name}",
        "description": metadata.get("description", ""),
        "parameters": parameters,
        "responses": metadata.get(
            "responses",
            {
                "200": {"description": "Success"},
                "412": {"description": "Validation error"},
            },
        ),
    }
    if "tags" in metadata:
        operation["tags"] = metadata["tags"]
    return operation, request_body


def _parameters_and_request_body(
    action: Any,
    http_method: str,
    path_parameter_names: set[str],
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    from tg.validation import RequireValue

    validators = _validators_from_action(action)
    parameters = []
    body_properties = {}
    required_body_properties = []

    for param_name, param in inspect.signature(action).parameters.items():
        if param_name in {"self", "cls"} or param.kind in {
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        }:
            continue

        validator = validators.get(param_name)
        schema = _schema_from_parameter(param, validator)
        required = param.default == inspect.Parameter.empty or isinstance(
            validator,
            RequireValue,
        )

        if param_name in path_parameter_names:
            parameters.append(
                {
                    "name": param_name,
                    "in": "path",
                    "required": True,
                    "schema": schema,
                },
            )
        elif http_method in HTTP_METHODS_WITH_BODY:
            body_properties[param_name] = schema
            if required:
                required_body_properties.append(param_name)
        else:
            parameters.append(
                {
                    "name": param_name,
                    "in": "query",
                    "required": required,
                    "schema": schema,
                },
            )

    if not body_properties:
        return parameters, None

    schema = {"type": "object", "properties": body_properties}
    if required_body_properties:
        schema["required"] = required_body_properties
    return parameters, {"content": {"application/json": {"schema": schema}}}


def _validators_from_action(action: Any) -> dict[str, Any]:
    decoration = getattr(action, "decoration", None)
    if decoration is None:
        return {}

    validators = {}
    for validation in decoration.validations:
        validators.update(validation.validators or {})
    return validators


def _schema_from_parameter(param: inspect.Parameter, validator: Any) -> dict[str, str]:
    schema = (
        _schema_from_validator(validator)
        if validator is not None
        else {"type": "string"}
    )

    if param.annotation is str:
        return {"type": "string"}
    if param.annotation is int:
        return {"type": "integer"}
    if param.annotation is float:
        return {"type": "number"}
    if param.annotation is bool:
        return {"type": "boolean"}
    return schema


def _schema_from_validator(validator: Any) -> dict[str, str]:
    from tg.validation import Convert, RequireValue

    if isinstance(validator, Convert):
        target_type = getattr(validator, "target", None) or getattr(
            validator, "_func", None
        )
        if target_type is int:
            return {"type": "integer"}
        if target_type is float:
            return {"type": "number"}
        if target_type is bool:
            return {"type": "boolean"}
        return {"type": "string"}

    if isinstance(validator, RequireValue):
        return {"type": "string"}

    try:
        from formencode.validators import (
            Bool,
            DateConverter,
            DateTime,
            Email,
            Float,
            Int,
        )
    except ImportError:
        return {"type": "string"}

    if isinstance(validator, Int):
        return {"type": "integer"}
    if isinstance(validator, Float):
        return {"type": "number"}
    if isinstance(validator, Bool):
        return {"type": "boolean"}
    if isinstance(validator, Email):
        return {"type": "string", "format": "email"}
    if isinstance(validator, DateConverter):
        return {"type": "string", "format": "date"}
    if isinstance(validator, DateTime):
        return {"type": "string", "format": "date-time"}
    return {"type": "string"}


def _docstring_metadata(docstring: str | None) -> dict[str, Any]:
    if not docstring:
        return {}

    description, separator, metadata_text = docstring.partition("---")
    metadata = {"description": description.strip()}
    if not separator:
        return metadata

    parsed = yaml.safe_load(metadata_text) or {}
    if isinstance(parsed, dict):
        metadata.update(_stringify_response_codes(parsed))
    return metadata


def _stringify_response_codes(metadata: dict[str, Any]) -> dict[str, Any]:
    responses = metadata.get("responses")
    if isinstance(responses, dict):
        metadata = dict(metadata)
        metadata["responses"] = {
            str(status): value for status, value in responses.items()
        }
    return metadata


def _first_required_parameter_name(action: Any) -> str | None:
    for param_name, param in inspect.signature(action).parameters.items():
        if param_name in {"self", "cls"}:
            continue
        if param.default == inspect.Parameter.empty:
            return param_name
    return None


def _path_parameter_names(path: str) -> set[str]:
    return {part.split("}", 1)[0] for part in path.split("{")[1:]}


def _join_paths(prefix: str, name: str) -> str:
    return f"/{prefix.strip('/')}/{name.strip('/')}".replace("//", "/")
