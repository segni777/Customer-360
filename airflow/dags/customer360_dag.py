"""Optional Airflow 3 DAG. Install the repo in the worker's environment first."""
from datetime import datetime, timedelta, timezone
import os

from airflow.sdk import dag, task, get_current_context

@dag(
    dag_id='customer360_daily',
    description='Validate a landed immutable batch, update Customer 360, publish safe exports',
    schedule=None,
    start_date=datetime(2026, 12, 1, tzinfo=timezone.utc),
    catchup=False,
    max_active_runs=1,
    params={'batch_id': '2026-12-02', 'as_of': '2026-12-02'},
    tags=['portfolio', 'customer360'],
)
def customer360_daily():
    @task(retries=2, retry_delay=timedelta(seconds=10))
    def ingest_and_model():
        from customer360.pipeline import PROJECT, run_batch
        context = get_current_context()
        params = context['params']
        data_dir = os.environ.get('C360_DATA_DIR', str(PROJECT / 'data'))
        result = run_batch(data_dir, params['batch_id'], params['as_of'])
        # Only operational metadata in XCom; never raw customer payloads.
        return {'batch_id': result['batch_id'], 'run_id': result['run_id']}

    @task(retries=2, retry_delay=timedelta(seconds=10))
    def publish_exports(_run_metadata):
        from customer360.pipeline import PROJECT
        from customer360.report import publish
        path = publish(os.environ.get('C360_DATA_DIR', str(PROJECT / 'data')))
        return str(path)

    publish_exports(ingest_and_model())

customer360_daily()
