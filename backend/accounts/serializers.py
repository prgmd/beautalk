from rest_framework import serializers
from .models import SkinProfile, UserInfo


# 프로필 리스트의 최대 항목 수.
# 이 값들은 그대로 LLM 프롬프트에 주입되므로 개수 제한이 없으면
# 항목당 50자 제한이 있어도 전체 프롬프트를 무제한으로 부풀릴 수 있다.
MAX_PROFILE_LIST_ITEMS = 20


class SkinProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = SkinProfile
        fields = ['skin_type', 'concerns', 'avoid_ingredients', 'updated_at']
        read_only_fields = ['updated_at']

    @staticmethod
    def _validate_string_list(value):
        if not isinstance(value, list):
            raise serializers.ValidationError('리스트 형식이어야 합니다.')
        if len(value) > MAX_PROFILE_LIST_ITEMS:
            raise serializers.ValidationError(
                f'최대 {MAX_PROFILE_LIST_ITEMS}개까지 입력할 수 있습니다.'
            )
        if any(not isinstance(item, str) or len(item) > 50 for item in value):
            raise serializers.ValidationError('각 항목은 50자 이하의 문자열이어야 합니다.')
        return value

    def validate_concerns(self, value):
        return self._validate_string_list(value)

    def validate_avoid_ingredients(self, value):
        return self._validate_string_list(value)


class UserInfoSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserInfo
        fields = ['email', 'auth_provider', 'nickname', 'created_at']
        # nickname만 편집 가능(나머지는 가입 시 확정된 식별 정보).
        read_only_fields = ['email', 'auth_provider', 'created_at']

    def validate_nickname(self, value):
        value = (value or '').strip()
        if len(value) > 30:
            raise serializers.ValidationError('닉네임은 30자 이하여야 합니다.')
        return value
