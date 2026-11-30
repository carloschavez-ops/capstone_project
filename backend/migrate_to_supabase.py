"""Copia las cuentas y los datos locales a PostgreSQL antes del despliegue."""

import argparse
import json
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError

from backend.backups import maintenance_lock, runtime_paths
from backend.cloud_transfer import import_sqlite
from backend.database import configure_engine, configured_database, engine_options


def main(argv=None):
    parser = argparse.ArgumentParser(description="Trasladar Pizza Pronto de SQLite a Supabase")
    parser.add_argument("--source", type=Path, help="SQLite de origen; por defecto instance/pizza_pronto.db")
    parser.add_argument("--uploads", type=Path, help="Carpeta de imágenes de origen")
    parser.add_argument("--confirm-import", action="store_true", required=True,
                        help="Confirma la copia hacia el DATABASE_URL configurado")
    args = parser.parse_args(argv)
    _, default_source, default_uploads, _ = runtime_paths()
    source = (args.source or default_source).resolve()
    engine = None
    try:
        url = configured_database()
        if url.get_backend_name() != "postgresql":
            raise ValueError("Configura DATABASE_URL con la conexión PostgreSQL de Supabase.")
        if not source.is_file():
            raise ValueError("No existe la base SQLite de origen.")
        engine = create_engine(url, **engine_options(url))
        configure_engine(engine)
        with maintenance_lock(source.parent):
            result = import_sqlite(source, engine, args.uploads or default_uploads)
        print(json.dumps({"importacion_completada": True, **result}, ensure_ascii=False, indent=2))
    except (ValueError, OSError) as error:
        parser.exit(1, f"No se completó la importación: {error}\n")
    except SQLAlchemyError:
        parser.exit(1, "No se completó la importación. Revisa DATABASE_URL, la contraseña, la conexión y los permisos del destino. Se revirtieron los datos de la operación.\n")
    finally:
        if engine:
            engine.dispose()


if __name__ == "__main__":
    main()
