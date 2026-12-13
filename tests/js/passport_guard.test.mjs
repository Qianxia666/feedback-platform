#!/usr/bin/env node
/**
 * 密码显隐按钮「图标缺失」空值守卫回归测试（无浏览器环境）
 * ---------------------------------------------------------------------------
 * 缺陷（P1）：static/js/passport.js 的点击处理器只守了 `input`，却在
 *   `open.classList.add(...)` / `closed.classList.remove(...)`
 *   上无保护地使用了 `.eye-open` / `.eye-closed` 的查询结果。任何只渲染
 *   `<button class="password-toggle">` + `<input>`、没渲染两个图标 span 的
 *   模板（换主题、精简版、自定义页面）一旦点击按钮就抛
 *   `TypeError: Cannot read properties of null (reading 'classList')`，
 *   密码框再也切不回明文态，控制台留一条未捕获异常。
 *
 * 为什么不用 jsdom/Playwright：项目无前端构建、无浏览器依赖。这里沿用
 * tests/js/paper_escape.test.mjs 的做法——把真实源码放进 vm 沙箱执行，
 * 只桩出脚本用到的 DOM 能力，断言打的是真实代码。
 *
 * 运行：node tests/js/passport_guard.test.mjs
 * 对比历史版本（复现修复前失败）：
 *   P1_PASSPORT_JS=/tmp/p1_r2_passport.js.bak node tests/js/passport_guard.test.mjs
 */

import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const SCRIPT_PATH = process.env.P1_PASSPORT_JS
    || fileURLToPath(new URL('../../static/js/passport.js', import.meta.url));
const source = fs.readFileSync(SCRIPT_PATH, 'utf8');

/* ------------------------------------------------------- 最小 DOM 桩 ---- */

/**
 * 桩只认识脚本真实用到的选择器；出现别的选择器直接抛错，
 * 避免「脚本换了选择器、桩默默返回空数组、断言因此假通过」。
 */
const KNOWN_SELECTORS = new Set(['input', '.password-toggle', '.eye-open', '.eye-closed']);

function createElement(tagName, { classes = [], type = null } = {}) {
    const el = {
        tagName: tagName.toUpperCase(),
        type,
        parent: null,
        children: [],
        classes: new Set(classes),
        listeners: Object.create(null),
        /** 记录 classList 变更，便于断言「谁被隐藏/显示」 */
        classLog: [],
    };

    el.classList = {
        add(name) {
            el.classes.add(name);
            el.classLog.push(['add', name]);
        },
        remove(name) {
            el.classes.delete(name);
            el.classLog.push(['remove', name]);
        },
        toggle(name, force) {
            const on = force === undefined ? !el.classes.has(name) : Boolean(force);
            if (on) el.classes.add(name);
            else el.classes.delete(name);
            el.classLog.push(['toggle', name, on]);
            return on;
        },
        contains(name) { return el.classes.has(name); },
    };

    Object.defineProperty(el, 'parentElement', { get: () => el.parent });
    el.appendChild = (child) => { child.parent = el; el.children.push(child); return child; };

    function walk(node, out) {
        for (const child of node.children) {
            out.push(child);
            walk(child, out);
        }
        return out;
    }

    function matches(node, selector) {
        assert.ok(KNOWN_SELECTORS.has(selector), '桩不支持的选择器: ' + selector);
        if (selector === 'input') return node.tagName === 'INPUT';
        return node.classes.has(selector.slice(1));
    }

    el.querySelector = (selector) => walk(el, []).find((node) => matches(node, selector)) || null;
    el.querySelectorAll = (selector) => walk(el, []).filter((node) => matches(node, selector));
    el.addEventListener = (type, fn) => { (el.listeners[type] ||= []).push(fn); };
    el.click = () => {
        for (const fn of (el.listeners.click || []).slice()) fn({ type: 'click', target: el });
    };

    return el;
}

function createDocument() {
    const root = createElement('#document');
    const document = {
        listeners: Object.create(null),
        addEventListener(type, fn) { (document.listeners[type] ||= []).push(fn); },
        querySelectorAll(selector) {
            assert.ok(selector === '.password-toggle', '桩不支持的 document 选择器: ' + selector);
            const out = [];
            const walk = (node) => {
                for (const child of node.children) {
                    if (child.classes.has('password-toggle')) out.push(child);
                    walk(child);
                }
            };
            walk(root);
            return out;
        },
        dispatch(type) {
            for (const fn of (document.listeners[type] || []).slice()) {
                fn({ type, target: document });
            }
        },
    };
    return { document, root };
}

/**
 * 起一个干净沙箱并执行真实脚本，再派发 DOMContentLoaded（顺序同浏览器）。
 * withIcons=true 渲染完整按钮结构；false 只渲染 input（复现触发缺陷的模板）。
 */
function createFixture({ withIcons = true, withInput = true } = {}) {
    const { document, root } = createDocument();

    const button = createElement('button', { classes: ['password-toggle'] });
    // 结构对齐真实模板 templates/register.html:59-62：两个图标 span 是 button 的子节点
    if (withIcons) {
        button.appendChild(createElement('span', { classes: ['eye-open'] }));
        button.appendChild(createElement('span', { classes: ['eye-closed', 'hidden'] }));
    }
    const wrapper = createElement('div');
    if (withInput) {
        wrapper.appendChild(createElement('input', { type: 'password' }));
    }
    wrapper.appendChild(button);
    root.appendChild(wrapper);

    vm.runInNewContext(source, { document, window: { addEventListener() {} }, console });
    document.dispatch('DOMContentLoaded');

    return {
        button,
        input: wrapper.children.find((node) => node.tagName === 'INPUT') || null,
        open: button.children.find((node) => node.classes.has('eye-open')) || null,
        closed: button.children.find((node) => node.classes.has('eye-closed')) || null,
    };
}

/* ------------------------------------------------------------- 用例 ---- */

let passed = 0;
const failures = [];

function test(name, fn) {
    try {
        fn();
        passed += 1;
        console.log('✓ PASS  ' + name);
    } catch (error) {
        failures.push({ name, message: error.message });
        console.log('✗ FAIL  ' + name + '\n        ' + String(error.message).split('\n')[0]);
    }
}

test('图标缺失：点击不抛 TypeError，且密码框确实切成明文', () => {
    const env = createFixture({ withIcons: false });
    assert.doesNotThrow(() => env.button.click(), '图标缺失时点击不应抛错');
    assert.equal(env.input.type, 'text', '致命路径必须仍然生效：input.type 应变为 text');
});

test('图标缺失：二次点击仍不抛错，类型切回 password', () => {
    const env = createFixture({ withIcons: false });
    env.button.click();
    assert.doesNotThrow(() => env.button.click(), '第二次点击不应抛错');
    assert.equal(env.input.type, 'password', '二次点击应切回 password');
});

test('input 缺失：点击静默返回，不抛错', () => {
    const env = createFixture({ withIcons: true, withInput: false });
    assert.doesNotThrow(() => env.button.click(), '父级没有 input 时点击不应抛错');
    assert.equal(env.open.classList.contains('hidden'), false, '没有 input 时不改图标状态');
});

test('图标齐备：切明文时 eye-open 隐藏、eye-closed 显示', () => {
    const env = createFixture();
    env.button.click();
    assert.equal(env.input.type, 'text');
    assert.equal(env.open.classes.has('hidden'), true, 'eye-open 应被隐藏');
    assert.equal(env.closed.classes.has('hidden'), false, 'eye-closed 应显示');
});

test('图标齐备：切回密文时状态复原（幂等两轮）', () => {
    const env = createFixture();
    env.button.click();
    env.button.click();
    assert.equal(env.input.type, 'password');
    assert.equal(env.open.classes.has('hidden'), false, 'eye-open 应复原为显示');
    assert.equal(env.closed.classes.has('hidden'), true, 'eye-closed 应复原为隐藏');
});

test('只有 eye-open 半边图标：不抛错，缺失的 eye-closed 被跳过', () => {
    const { document, root } = createDocument();
    const button = createElement('button', { classes: ['password-toggle'] });
    const open = button.appendChild(createElement('span', { classes: ['eye-open'] }));
    const wrapper = createElement('div');
    wrapper.appendChild(createElement('input', { type: 'password' }));
    wrapper.appendChild(button);
    root.appendChild(wrapper);

    vm.runInNewContext(source, { document, window: { addEventListener() {} }, console });
    document.dispatch('DOMContentLoaded');

    assert.doesNotThrow(() => button.click(), '只缺一个图标时也不应抛错');
    assert.equal(open.classes.has('hidden'), true, '存在的 eye-open 仍应被隐藏');
});

/* ------------------------------------------------------------- 汇总 ---- */

const total = passed + failures.length;
console.log('\n' + passed + '/' + total + ' 用例通过' + (failures.length ? '，' + failures.length + ' 失败' : ''));
if (failures.length) {
    console.log('\n失败明细：');
    for (const failure of failures) console.log('- ' + failure.name + ': ' + failure.message);
    process.exitCode = 1;
}
