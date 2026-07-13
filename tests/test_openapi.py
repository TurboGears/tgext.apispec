import pytest
import tg
from tg import expose, validate
from tg.configuration import milestones
from tg.controllers import RestController, TGController
from tg.validation import Convert, RequireValue

from tgext.apispec.openapi import get_spec

tg.config.update(
    {
        "default_renderer": "json",
        "renderers": ["json"],
        "rendering_engines_options": {
            "json": {"content_type": "application/json"},
        },
        "rendering_engines_without_vars": {"json"},
    },
)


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


class CatalogController(TGController):
    movies = MoviesController()


class RootController(TGController):
    catalog = CatalogController()

    @expose("json")
    def index(self):
        """Return the generated API specification."""
        return get_spec(self).to_dict()

    @expose("genshi:home.html")
    def home(self):
        return {}


class InstanceRootController(TGController):
    def __init__(self):
        self.catalog = CatalogController()


class CyclicRootController(TGController):
    @expose("json")
    def index(self):
        return {}


class CyclicChildController(TGController):
    @expose("json")
    def index(self):
        return {}


@pytest.fixture(scope="module", autouse=True)
def started_tg():
    milestones.renderers_ready.reach()
    yield
    milestones.renderers_ready._reset()


def test_root_controller_builds_a_complete_spec_on_each_call():
    root = RootController()
    initial_state = root.__dict__.copy()

    document = root.index()
    spec = get_spec(root)
    next_spec = get_spec(root)

    assert "_apispec" not in root.__dict__
    assert root.__dict__ == initial_state
    assert spec is not next_spec
    assert document == spec.to_dict() == next_spec.to_dict()
    assert set(document["paths"]) == {
        "/",
        "/catalog/movies",
        "/catalog/movies/{movie_id}",
    }
    assert document["paths"]["/"]["get"]["description"] == (
        "Return the generated API specification."
    )


@pytest.mark.parametrize("prefix", ["/api", "/api/", "//api//"])
def test_get_spec_prefixes_paths_without_duplicate_slashes(prefix):
    paths = get_spec(RootController(), prefix=prefix).to_dict()["paths"]

    assert set(paths) == {
        "/api",
        "/api/catalog/movies",
        "/api/catalog/movies/{movie_id}",
    }
    assert all("//" not in path for path in paths)
    assert (
        paths["/api/catalog/movies/{movie_id}"]["get"]["operationId"]
        == "api_catalog_movies_get_one"
    )


def test_nested_rest_actions_preserve_parameters_bodies_and_docstrings():
    paths = get_spec(RootController()).to_dict()["paths"]

    list_operation = paths["/catalog/movies"]["get"]
    assert list_operation["tags"] == ["movies"]
    assert list_operation["responses"] == {
        "200": {"description": "Movies returned"},
    }
    assert list_operation["parameters"] == [
        {
            "name": "genre",
            "in": "query",
            "required": False,
            "schema": {"type": "string"},
        },
    ]

    detail_operation = paths["/catalog/movies/{movie_id}"]["get"]
    assert detail_operation["operationId"] == "catalog_movies_get_one"
    assert detail_operation["parameters"] == [
        {
            "name": "movie_id",
            "in": "path",
            "required": True,
            "schema": {"type": "string"},
        },
    ]

    create_operation = paths["/catalog/movies"]["post"]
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


def test_instance_subcontrollers_are_discovered():
    paths = get_spec(InstanceRootController()).to_dict()["paths"]

    assert "/catalog/movies" in paths


def test_get_spec_stops_at_an_ancestor_controller_reference():
    root = CyclicRootController()
    child = CyclicChildController()
    root.child = child
    child.root = root

    paths = get_spec(root).to_dict()["paths"]

    assert set(paths) == {"/", "/child"}
