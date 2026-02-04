from servbud.engine.core import ServiceTag
from servbud.util import estimate_missing_mileage, MAINTENANCE_SCHEDULE_MAP
from typing import List
from datetime import datetime
from enum import Enum

date_format = "%m/%d/%Y"

class TagItemStatus(Enum):
    OK_OR_SERVICED_RECENTLY = "OK_OR_SERVICED_RECENTLY"
    DUE_SOON = "DUE_SOON"
    DUE_NOW = "DUE_NOW"
    OVERDUE  = "OVERDUE"
    CRITICALLY_OVERDUE = "CRITICALLY_OVERDUE"
    EXCEPTIONALLY_OVERDUE = "EXCEPTIONALLY_OVERDUE"
    UNKNOWN = "UNKNOWN"
    VERIFY_IF_SELF_SERVICED_OR_MISSING_RECORDS = "VERIFY_IF_SELF_SERVICED_OR_MISSING_RECORDS"

def status_thresholds(tag: ServiceTag):
    if tag in MAINTENANCE_SCHEDULE_MAP:
        scheduled_distance = MAINTENANCE_SCHEDULE_MAP[tag]
        return {
            TagItemStatus.OK_OR_SERVICED_RECENTLY: scheduled_distance * 0.75,
            TagItemStatus.DUE_SOON: scheduled_distance * 0.8,
            TagItemStatus.DUE_NOW: scheduled_distance,
            TagItemStatus.OVERDUE: scheduled_distance * 1.05,
            TagItemStatus.CRITICALLY_OVERDUE: scheduled_distance * 1.4,
            TagItemStatus.EXCEPTIONALLY_OVERDUE: scheduled_distance * 3,
        }
    else:
        if "TIRES" in tag.name and "REPLACED" in tag.name: scheduled_distance = 40_000
        else: scheduled_distance = 20_000
        return {
            TagItemStatus.OK_OR_SERVICED_RECENTLY: scheduled_distance * 0.75,
            TagItemStatus.DUE_SOON: scheduled_distance * 0.8,
            TagItemStatus.DUE_NOW: scheduled_distance,
            TagItemStatus.OVERDUE: scheduled_distance * 1.05,
            TagItemStatus.CRITICALLY_OVERDUE: scheduled_distance * 1.4,
            TagItemStatus.EXCEPTIONALLY_OVERDUE: scheduled_distance * 3,
        }


class VehicleStatusAsOfRO:

    class Event:

        def __init__(self, date: str, mileage: int, tags: List[ServiceTag]):
            self.tags = set(tags)
            self.date = datetime.strptime(date, date_format)
            self.mileage = mileage

        def __dict__(self):
            return {
                "date": self.date.strftime(date_format),
                "mileage": self.mileage,
                "tags": [str(tag) for tag in self.tags]
            }

    def __init__(self, history):
        self.tags = set()

        self.events: List[VehicleStatusAsOfRO.Event] = []
        self.findings = []

        for date_mileage, tags in history.items():
            date, mileage = date_mileage.split(" - ")
            try:
                mileage = int(mileage.replace("mi", ""))
            except:
                mileage = -1
            event = self.Event(date=date, mileage=mileage, tags=[ServiceTag(tag) for tag in tags])
            self.events.append(event)
        for event in self.events:
            self.tags.update(event.tags)
        if len(self.events) > 1: estimate_missing_mileage(self.events)
        for tag in self.tags:
            self.findings.append(self.apply_rules(tag))



    def apply_rules(self, tag: ServiceTag):

        instances_overdue = 0
        distance_overdue = []
        time_overdue: datetime.date = None
        current_status = TagItemStatus.UNKNOWN
        where_serviced = [event for event in self.events if tag in event.tags]
        if tag in [ServiceTag.EMISSIONS_INSPECTION_PASSED,
                   ServiceTag.SAFETY_INSPECTION_PASSED,
                   ServiceTag.EMISSIONS_INSPECTION_FAILED,
                   ServiceTag.SAFETY_INSPECTION_FAILED]:
            return TagItemFinding(tag, TagItemStatus.VERIFY_IF_SELF_SERVICED_OR_MISSING_RECORDS)
        if not where_serviced:
            return TagItemStatus.UNKNOWN

        if len(where_serviced) == 1:
            last_service = where_serviced[0]
            distance_since_last_service = self.events[-1].mileage - last_service.mileage

            thresholds = status_thresholds(tag)

            for status, threshold in thresholds.items():
                if distance_since_last_service <= threshold:
                    current_status = status
                    break

        for i in range(1, len(where_serviced)):
            prev_event = where_serviced[i - 1]
            curr_event = where_serviced[i]
            distance_between_services = curr_event.mileage - prev_event.mileage
            if tag in MAINTENANCE_SCHEDULE_MAP:
                scheduled_distance = MAINTENANCE_SCHEDULE_MAP[tag]
                if distance_between_services > scheduled_distance:
                    instances_overdue += 1
                    hist_distance_overdue = distance_between_services - scheduled_distance
                    distance_overdue.append(hist_distance_overdue)

            if i == len(where_serviced) - 1:
                # Evaluate current status based on last service
                distance_since_last_service = self.events[-1].mileage - curr_event.mileage

                thresholds = status_thresholds(tag)

                for status, threshold in thresholds.items():
                    if distance_since_last_service <= threshold:
                        current_status = status
                        break






        average_distance_overdue = sum(distance_overdue) / len(distance_overdue) if distance_overdue else 0
        median_distance_overdue = sorted(distance_overdue)[len(distance_overdue) // 2] if distance_overdue else 0
        return TagItemFinding(tag,
                              current_status,
                              average_distance_overdue=average_distance_overdue,
                              median_distance_overdue=median_distance_overdue)

    def dump_status(self):
        hist = {}

        hist["tag_findings"] = [self.findings[i].__dict__() for i in range(len(self.findings))]
        hist["events"] = [self.events[i].__dict__() for i in range(len(self.events))]
        return hist





class TagItemMetadata:

    def __init__(self):
        pass

class TagItemFinding:

    def __init__(self, tag: ServiceTag, status: TagItemStatus, **metadata):
        self.tag = tag
        self.status = status
        self.average_distance_overdue = metadata.get("average_distance_overdue", None)
        self.median_distance_overdue = metadata.get("median_distance_overdue", None)
        if self.status == TagItemStatus.EXCEPTIONALLY_OVERDUE:
            self.status = (TagItemStatus.EXCEPTIONALLY_OVERDUE, TagItemStatus.VERIFY_IF_SELF_SERVICED_OR_MISSING_RECORDS)

    def __str__(self):
        return f"TagItemFinding(tag={self.tag}, status={self.status}, average_distance_overdue={self.average_distance_overdue}, median_distance_overdue={self.median_distance_overdue})"

    def __repr__(self):
        return self.__str__()

    def __dict__(self):
        return {
            "tag": str(self.tag),
            "status": str(self.status),
            "average_distance_overdue": self.average_distance_overdue,
            "median_distance_overdue": self.median_distance_overdue
        }