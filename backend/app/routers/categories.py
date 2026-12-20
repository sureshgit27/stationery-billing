import logging

from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Path,
    Response,
    status,
)

from mysql.connector import Error, errorcode
from mysql.connector.pooling import PooledMySQLConnection

from app.database import (
    fetch_one,
    fetch_all,
    execute_query,
    QueryResult,
)

from app import crud

from app.database import (
    get_db_connection,
    transaction,
)

from app.schemas import (
    CategoryCreate,
    CategoryUpdate,
    CategoryResponse,
)


logger = logging.getLogger(__name__)


router = APIRouter(
    prefix="/api/categories",
    tags=["Categories"],
)


DatabaseConnection = Annotated[
    PooledMySQLConnection,
    Depends(get_db_connection),
]


CategoryID = Annotated[
    int,
    Path(
        gt=0,
        le=18446744073709551615,
    ),
]

def handle_database_error(
    exc: Error,
) -> HTTPException:

    if exc.errno == 1062:

        return HTTPException(
            status_code=409,
            detail="Category name already exists",
        )

    if exc.errno in (1217, 1451):

        return HTTPException(
            status_code=409,
            detail=(
                "Cannot delete category because "
                "products are assigned to it"
            ),
        )

    temporary_errors = {
        1040,
        1205,
        1213,
        2002,
        2003,
        2006,
        2013,
        2055,
    }

    if exc.errno in temporary_errors:

        logger.exception(
            "Temporary category database failure"
        )

        return HTTPException(
            status_code=503,
            detail="Database temporarily unavailable",
        )

    logger.exception(
        "Unexpected category database error"
    )

    return HTTPException(
        status_code=500,
        detail="An unexpected database error occurred",
    )

def get_categories(
    connection: PooledMySQLConnection,
) -> list[dict]:

    query = """
        SELECT id, name, created_at
        FROM categories
        ORDER BY name ASC
    """

    return fetch_all(connection, query)


@router.get(
    "",
    response_model=list[CategoryResponse],
)
def list_categories(
    connection: DatabaseConnection,
):

    try:

        return crud.get_categories(connection)

    except Error as exc:

        raise handle_database_error(exc) from exc


@router.get(
    "/{category_id}",
    response_model=CategoryResponse,
)
def read_category(
    category_id: CategoryID,
    connection: DatabaseConnection,
):

    try:

        category = crud.get_category_by_id(
            connection,
            category_id,
        )

        if category is None:

            raise HTTPException(
                status_code=404,
                detail="Category not found",
            )

        return category

    except Error as exc:

        raise handle_database_error(exc) from exc


@router.post(
    "",
    response_model=CategoryResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_category(
    category: CategoryCreate,
    connection: DatabaseConnection,
):

    try:

        with transaction(connection):

            category_id = crud.create_category(
                connection,
                category.name,
            )

            created_category = crud.get_category_by_id(
                connection,
                category_id,
            )

            if created_category is None:

                raise RuntimeError(
                    "Created category could not be retrieved"
                )

            result = CategoryResponse.model_validate(
                created_category
            )

        return result

    except Error as exc:

        raise handle_database_error(exc) from exc


@router.put(
    "/{category_id}",
    response_model=CategoryResponse,
)
def edit_category(
    category_id: CategoryID,
    category: CategoryUpdate,
    connection: DatabaseConnection,
):

    try:

        with transaction(connection):

            existing_category = crud.lock_category_by_id(
                connection,
                category_id,
            )

            if existing_category is None:

                raise HTTPException(
                    status_code=404,
                    detail="Category not found",
                )

            crud.update_category(
                connection,
                category_id,
                category.name,
            )

            updated_category = crud.get_category_by_id(
                connection,
                category_id,
            )

            if updated_category is None:

                raise RuntimeError(
                    "Updated category could not be retrieved"
                )

            result = CategoryResponse.model_validate(
                updated_category
            )

        return result

    except Error as exc:

        raise handle_database_error(exc) from exc


@router.delete(
    "/{category_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
def remove_category(
    category_id: CategoryID,
    connection: DatabaseConnection,
):

    try:

        with transaction(connection):

            category = crud.lock_category_by_id(
                connection,
                category_id,
            )

            if category is None:

                raise HTTPException(
                    status_code=404,
                    detail="Category not found",
                )

            crud.delete_category(
                connection,
                category_id,
            )

        return Response(
            status_code=status.HTTP_204_NO_CONTENT
        )

    except Error as exc:

        raise handle_database_error(exc) from exc


