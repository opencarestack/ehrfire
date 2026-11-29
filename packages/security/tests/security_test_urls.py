from django.http import JsonResponse
from django.urls import path


def echo(request):
    return JsonResponse({"size": len(request.body), "authenticated": request.user.is_authenticated})


urlpatterns = [path("probe/", echo)]
