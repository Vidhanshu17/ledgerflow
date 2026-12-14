from drf_spectacular.utils import extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from .permissions import IsActiveTenant
from .serializers import OrganizationSerializer


class TenantMeView(APIView):
    permission_classes = [IsActiveTenant]

    @extend_schema(
        summary="Get authenticated tenant details",
        responses={200: OrganizationSerializer},
    )
    def get(self, request):
        org = request.user.organization
        return Response(
            {
                "organization": OrganizationSerializer(org).data,
                "api_key_prefix": request.user.api_key.prefix,
            }
        )
