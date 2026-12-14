/* 报头日期 */
(function () {
    var el = document.getElementById('paper-date');
    if (!el) return;
    var now = new Date();
    var d = new Intl.DateTimeFormat('zh-CN', {
        timeZone: 'Asia/Shanghai', year: 'numeric', month: 'numeric', day: 'numeric'
    }).format(now);
    var w = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', weekday: 'long' }).format(now);
    el.textContent = d + ' · ' + w;
})();

/* 管理菜单开关（子页面沿用） */
document.addEventListener('DOMContentLoaded', function () {
    var toggle = document.getElementById('admin-menu-toggle');
    var menu = document.getElementById('admin-menu');
    if (toggle && menu) {
        toggle.addEventListener('click', function (e) {
            e.stopPropagation();
            menu.classList.toggle('hidden');
        });
        document.addEventListener('click', function (e) {
            if (!toggle.contains(e.target) && !menu.contains(e.target)) {
                menu.classList.add('hidden');
            }
        });
    }
});

/* 防重复提交 + 提交中状态（loading 三态里的 loading）
   1) 连点/双击提交只发一次请求
   2) 提交瞬间禁用按钮、打 aria-busy 与 data-submitting，配合 issue.css 的 :disabled 样式
   3) 若其它监听器（如模板 onsubmit 里的 confirm）取消了提交，不留下"假死"表单 */
document.addEventListener('DOMContentLoaded', function () {
    var forms = document.querySelectorAll('form');
    Array.prototype.forEach.call(forms, function (form) {
        // 下载型表单（如导出数据库）不会导航、也不会触发 pageshow，
        // 打上 submitting 锁后就再也没有复原路径，第二次点击会被静默拦掉。
        if (form.hasAttribute('data-skip-submit-guard')) return;
        form.addEventListener('submit', function (e) {
            if (e.defaultPrevented) return;                 // confirm() 已被取消
            if (form.getAttribute('data-submitting') === 'true') {
                e.preventDefault();                          // 重复提交，直接拦掉
                return;
            }
            form.setAttribute('data-submitting', 'true');

            var buttons = form.querySelectorAll('button[type="submit"], input[type="submit"]');
            Array.prototype.forEach.call(buttons, function (btn) {
                btn.setAttribute('aria-busy', 'true');
                btn.disabled = true;
            });
        });
    });

    // 把仍卡在"提交中"的表单复原（bfcache 返回、Esc 中止加载两处共用）
    function restoreStuckForms() {
        var stuck = document.querySelectorAll('form[data-submitting="true"]');
        Array.prototype.forEach.call(stuck, function (form) {
            form.removeAttribute('data-submitting');
            var buttons = form.querySelectorAll('button[type="submit"], input[type="submit"]');
            Array.prototype.forEach.call(buttons, function (btn) {
                btn.removeAttribute('aria-busy');
                btn.disabled = false;
            });
        });
    }

    // bfcache 返回（浏览器后退）时表单还停在 disabled，需要复原，否则页面变死
    window.addEventListener('pageshow', function (e) {
        if (!e.persisted) return;
        restoreStuckForms();
    });

    // Esc 中止浏览器加载不会进入 bfcache（persisted 为 false），pageshow 那条路不生效，
    // 按钮会永久 disabled。这里只在按键时被动复原，不 preventDefault，避免干扰浏览器原生停止加载。
    document.addEventListener('keydown', function (e) {
        if (e.key !== 'Escape') return;
        restoreStuckForms();
    });
});
