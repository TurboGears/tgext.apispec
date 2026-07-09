from types import SimpleNamespace

from apispec import APISpec
from apispec.ext.marshmallow import MarshmallowPlugin
from tg import expose, validate
from tg.controllers import RestController, TGController
from tg.validation import Convert, RequireValue

from tgext.apispec.openapi import get_spec, register_controller


class MoviesController(RestController):
    @expose("json")
    def get_all(self, genre=None):
        """List movies.

        ---
        tags: [movies]
        responses:
          200:
            description: Movies returned
        """
        return {}

    @expose("json")
    def get_one(self, movie_id):
        """Get one movie."""
        return {}

    @expose("json")
    @validate({"title": RequireValue(), "year": Convert(int)})
    def post(self, title, year=None):
        """Create a new movie.

        ---
        tags: [movies]
        responses:
          201:
            description: Movie created
          412:
            description: Validation error
        """
        return {}

    @expose("genshi:movies.html")
    def html(self):
        return {}


class RootController(TGController):
    movies = MoviesController()


class InstanceRootController(TGController):
    def __init__(self):
        self.movies = MoviesController()


def make_spec():
    return APISpec(
        title="Test API",
        version="1.0.0",
        openapi_version="3.0.0",
        plugins=[MarshmallowPlugin()],
    )


def test_get_spec_reuses_application_spec():
    app = SimpleNamespace(config={"api.title": "Configured API"})

    spec = get_spec(app)

    assert spec is get_spec(app)
    assert spec.to_dict()["info"] == {"title": "Configured API", "version": "1.0.0"}
    assert "Error" in spec.to_dict()["components"]["schemas"]


def test_register_controller_uses_rest_paths_and_parameter_locations():
    spec = make_spec()

    register_controller(spec, MoviesController(), controller_name="movies")

    paths = spec.to_dict()["paths"]
    assert set(paths) == {"/movies", "/movies/{movie_id}"}

    list_operation = paths["/movies"]["get"]
    assert list_operation["tags"] == ["movies"]
    assert list_operation["responses"] == {"200": {"description": "Movies returned"}}
    assert list_operation["parameters"] == [
        {
            "name": "genre",
            "in": "query",
            "required": False,
            "schema": {"type": "string"},
        },
    ]

    detail_operation = paths["/movies/{movie_id}"]["get"]
    assert detail_operation["parameters"] == [
        {
            "name": "movie_id",
            "in": "path",
            "required": True,
            "schema": {"type": "string"},
        },
    ]

    create_operation = paths["/movies"]["post"]
    assert create_operation["parameters"] == []
    assert create_operation["tags"] == ["movies"]
    assert create_operation["responses"] == {
        "201": {"description": "Movie created"},
        "412": {"description": "Validation error"},
    }
    assert create_operation["requestBody"] == {
        "content": {
            "application/json": {
                "schema": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "year": {"type": "integer"},
                    },
                    "required": ["title"],
                },
            },
        },
    }


def test_register_controller_recurses_into_class_subcontrollers():
    spec = make_spec()

    register_controller(spec, RootController(), controller_name="api")

    assert "/api/movies" in spec.to_dict()["paths"]


def test_register_controller_recurses_into_instance_subcontrollers():
    spec = make_spec()

    register_controller(spec, InstanceRootController(), controller_name="api")

    assert "/api/movies" in spec.to_dict()["paths"]
