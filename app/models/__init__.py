"""Import every model here so Alembic and Base.metadata can see it."""
from app.models.app_setting import AppSetting
from app.models.automation import Campaign, CampaignRun, ImportBatch, SearchCoverage
from app.models.business import Business, BusinessSource, Contact, DuplicateCandidate
from app.models.category import Category, CategorySearchPhrase, CategorySourceTag
from app.models.communications import MessageTemplate, SalesArgument
from app.models.crm import ActivityLog, Interaction, Reminder
from app.models.demo import DemoAsset, DemoSite, DemoVersion
from app.models.geo import GeoImport, GeoPlace
from app.models.job import Job, JobEvent
from app.models.publishing import DemoFeedback, DemoPublication
from app.models.sales import Deal, Proposal, ProposalItem, ProposalStatusHistory, ServiceItem
from app.models.scoring import LeadScore
from app.models.sequences import Notification, Sequence, SequenceEnrollment, SequenceStep
from app.models.tags import BusinessTag, SavedView, Tag
from app.models.verification import WebsiteCheck, WebsiteCheckEvidence

__all__ = [
    "ActivityLog",
    "AppSetting",
    "Business",
    "BusinessSource",
    "BusinessTag",
    "Campaign",
    "CampaignRun",
    "Category",
    "CategorySearchPhrase",
    "CategorySourceTag",
    "Contact",
    "Deal",
    "DemoAsset",
    "DemoFeedback",
    "DemoPublication",
    "DemoSite",
    "DemoVersion",
    "DuplicateCandidate",
    "GeoImport",
    "GeoPlace",
    "ImportBatch",
    "Interaction",
    "Job",
    "JobEvent",
    "LeadScore",
    "MessageTemplate",
    "Notification",
    "Proposal",
    "ProposalItem",
    "ProposalStatusHistory",
    "Reminder",
    "SalesArgument",
    "SavedView",
    "SearchCoverage",
    "Sequence",
    "SequenceEnrollment",
    "SequenceStep",
    "ServiceItem",
    "Tag",
    "WebsiteCheck",
    "WebsiteCheckEvidence",
]

