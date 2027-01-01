"""安泰医疗 EMR 平台 URL 路由。"""
from django.urls import path

from records import views

urlpatterns = [
    path("healthz", views.healthz),
    path("api/patients", views.patients_collection),
    path("api/patients/<int:pid>", views.patient_detail),
    path("api/patients/<int:pid>/encounters", views.patient_encounters),
    path("api/encounters", views.encounters_collection),
    path("api/encounters/<int:eid>", views.encounter_detail),
    path("api/encounters/<int:eid>/discharge", views.encounter_discharge),
    path("api/encounters/<int:eid>/medications", views.medications_collection),
    path("api/medications", views.medications_list),
    path("api/medications/<int:mid>/administer", views.medication_administer),
    path("api/ops/audit", views.ops_audit),
    path("api/ops/boom", views.ops_boom),
]

handler404 = "records.views.json_404"
handler500 = "records.views.json_500"
