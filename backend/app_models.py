from datetime import date as Date
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from backend.config import setting

# The Task Name choices on ACE's Daily Task Report (docs/ace-portal-reference.md section 4.2).
TASK_NAMES = ('Analyzing', 'Application Deployment', 'Bug', 'Conduct Interview', 'Configuration', 'Critical Issue',
              'Data Import', 'Demo', 'Design', 'Discussion Only', 'Documentation', 'Enhancement', 'HIS Enquiry', 'HTML',
              'Machine Interface', 'Meeting', 'Merging', 'New Requirement', 'News Update', 'Online/Offline Support',
              'Testing', 'Through Change Request', 'Training')
TaskName = Literal[TASK_NAMES]
# Fallbacks for a row whose client cannot be told from its ticket, its description or the person's tickets
# (services/row_clients.py); ACE_TS_* are values saved by the older Settings, these defaults the developers' values.
DEFAULT_CLIENT, DEFAULT_MODULE, DEFAULT_TASK_NAME = 'Augastam (New Product)', 'Augastam ai', 'New Requirement'


def ts_client() -> str:
    return setting('ACE_TS_CLIENT').strip() or DEFAULT_CLIENT


def ts_module() -> str:
    return setting('ACE_TS_MODULE').strip() or DEFAULT_MODULE


def ts_task_name() -> str:
    name = setting('ACE_TS_TASKNAME').strip()
    return name if name in TASK_NAMES else DEFAULT_TASK_NAME


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class ReviewDay(StrictModel):
    day: Date


class Task(StrictModel):
    client: str = Field(default_factory=ts_client, min_length=1, max_length=200)
    module: str = Field(default_factory=ts_module, min_length=1, max_length=200)
    taskName: TaskName = Field(default_factory=ts_task_name)
    description: str = Field(min_length=1, max_length=500)
    start: str = Field(pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$')
    end: str = Field(pattern=r'^(?:[01]\d|2[0-3]):[0-5]\d$')
    ticket: str | None = Field(default=None, pattern=r'^ASPL-\d{5,8}$')
    matchReason: str | None = None
    evidence: str | None = Field(default=None, max_length=600)

    @model_validator(mode='after')
    def ticket_prefix(self):
        if self.ticket and not self.description.startswith(f'[{self.ticket}] '):
            raise ValueError('A selected ticket must prefix its task description.')
        return self


class DayPlan(StrictModel):
    date: Date
    workplace: Literal['Office', 'Home']
    totalHours: str = Field(pattern=r'^\d{2}:[0-5]\d$')
    tasks: list[Task] = Field(min_length=1, max_length=40)
    warnings: list[str] = Field(default_factory=list)
    activitySummary: str | None = None

    @model_validator(mode='after')
    def valid_day(self):
        from backend.app_rules import validate_day
        validate_day(self)
        return self


class Ticket(StrictModel):
    ticket: str = Field(pattern=r'^ASPL-\d{5,8}$')
    description: str
    client: str = ''
    module: str = ''
    taskType: str = ''
    status: str = ''
