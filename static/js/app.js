// KnowVault - 通用前端逻辑

// 主题同步（服务端 cookie 已设置初始值，此处仅做 localStorage 同步兜底）
function initTheme() {
    var current = document.documentElement.getAttribute('data-theme');
    if (current === 'dark' || current === 'light') return;
    const savedTheme = localStorage.getItem('kv-theme') || 'light';
    document.documentElement.setAttribute('data-theme', savedTheme);
}

// Toast 提示
function showToast(message, type = 'info') {
    const toast = document.createElement('div');
    toast.className = `fixed top-20 left-1/2 -translate-x-1/2 px-4 py-2 bg-apple-dark text-white text-sm rounded-full shadow-lg z-50 animate-fade-in`;
    toast.textContent = message;
    document.body.appendChild(toast);
    setTimeout(() => {
        toast.style.opacity = '0';
        toast.style.transition = 'opacity 0.3s ease';
        setTimeout(() => toast.remove(), 300);
    }, 2000);
}

// 初始化
document.addEventListener('DOMContentLoaded', function() {
    initTheme();
});
