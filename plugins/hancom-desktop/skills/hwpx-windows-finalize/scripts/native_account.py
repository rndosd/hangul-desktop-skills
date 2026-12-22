"""Say, before any file is made, whether this process can reach the person's Hangul at all.

Codex can run sandboxed commands as a separate Windows account (CodexSandboxOffline or
CodexSandboxOnline). That account has its own registry, so the reviewed security module looks
unregistered there although it is fine for the logged-in user. Nothing is changed or worked
around here: the only way on is the host's own approval to run the same command as that user.
"""
import os

SANDBOX_PREFIX = 'codexsandbox'
NEXT = ('샌드박스에서 한글 실행을 중단했습니다. 보안 모듈이나 레지스트리를 바꾸지 마세요. '
        '똑같은 명령 하나만 샌드박스 밖(평소 로그인한 계정)에서 실행하도록 승인을 요청하세요. 만들어진 파일이 없어 같은 명령을 그대로 쓰면 됩니다. '
        '승인을 받을 수 없으면 한글 확인을 "미확인"으로 알리고 멈추세요. 화면 조작이나 다른 방법으로 우회하지 않습니다.')
REASONS = {
    'SECURITY_REGISTRY_MISMATCH': '이 계정에 검토한 보안 모듈이 등록되어 있지 않습니다. 평소 로그인한 계정인지 먼저 확인하세요. 자동으로 등록하지 않습니다.',
    'SECURITY_REGISTRY_PATH_CHANGED': '등록된 보안 모듈의 위치가 검토한 것과 다릅니다. 사용자에게 알리고 멈추세요.',
    'SECURITY_MODULE_DISABLED': '보안 모듈이 한글 설정에서 꺼져 있습니다. 사용자에게 알리고 멈추세요.',
    'PROCESS_CONFLICT': '한글이 이미 열려 있습니다. 사용자가 저장하고 닫은 뒤 다시 실행하세요. 대신 닫지 않습니다.',
    'DESKTOP_INSTALLATION_CHANGED': '설치된 한글이 설정할 때와 다릅니다. PC 설정을 새로 만들어야 합니다.',
    'NORMAL_LOGGED_IN_USER_REQUIRED': '관리자나 시스템 계정이 아닌, 평소 로그인한 사용자로 실행해야 합니다.',
    'DESKTOP_NOT_CONFIGURED': '이 PC의 한글 설정이 아직 없습니다. 설치 안내에 따라 먼저 설정하세요.',
}


def account_name():
    """The account of this process, not the USERNAME variable a sandbox may inherit."""
    if os.name != 'nt':
        return ''
    import ctypes
    size = ctypes.c_ulong(257)
    name = ctypes.create_unicode_buffer(size.value)
    return name.value if ctypes.windll.advapi32.GetUserNameW(name, ctypes.byref(size)) else ''


def sandbox_block(name=None):
    """Block dedicated accounts and the packaged Codex sandbox before creating files."""
    # The package family alone is also inherited by approved commands.
    temp = os.environ.get('TEMP', '').replace('\\', '/').lower()
    packaged = os.environ.get('CODEX_WINDOWS_SANDBOX_PACKAGE_FAMILY') and '/ac/#!sandbox.' in temp
    name = account_name() if name is None else name
    if not packaged and not name.lower().startswith(SANDBOX_PREFIX):
        return None
    return {'status': 'BLOCKED_SANDBOX_ACCOUNT', 'account': name, 'comCreated': 'NOT_CALLED', 'securityModuleRegistered': 'NOT_CALLED',
            'filesCreated': False, 'settingsChanged': False, 'automaticRetry': False, 'nextStep': NEXT}


def reason(error):
    """A plain sentence for a known preflight error code."""
    return next((text for code, text in REASONS.items() if str(error or '').startswith(code)), None)
