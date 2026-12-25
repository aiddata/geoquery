from django.urls import path

from . import views

app_name = "visualize"

urlpatterns = [
    path(
        "request/<uuid:id>/",
        views.RequestVisualizationDataView.as_view(),
        name="request-data",
    ),
    path(
        "request/<uuid:id>/export/",
        views.request_export,
        name="request-export",
    ),
    path(
        "explore/available/",
        views.ExploreAvailableView.as_view(),
        name="explore-available",
    ),
    path(
        "selection/",
        views.SelectionDataView.as_view(),
        name="selection-data",
    ),
    path(
        "explore/",
        views.ExploreDataView.as_view(),
        name="explore-data",
    ),
]
