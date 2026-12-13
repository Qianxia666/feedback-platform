/* 密码显隐 */
(function () {
    document.addEventListener('DOMContentLoaded', function () {
        document.querySelectorAll('.password-toggle').forEach(function (btn) {
            btn.addEventListener('click', function () {
                // 三个元素都可能缺失（主题精简、按需渲染、自定义模板），
                // 任一为空时都必须提前收手，否则点击即抛 TypeError。
                var input = btn.parentElement ? btn.parentElement.querySelector('input') : null;
                if (!input) return;
                var open = btn.querySelector('.eye-open');
                var closed = btn.querySelector('.eye-closed');
                var toText = input.type === 'password';
                input.type = toText ? 'text' : 'password';
                if (open) open.classList.toggle('hidden', toText);
                if (closed) closed.classList.toggle('hidden', !toText);
            });
        });
    });
})();
