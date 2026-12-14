#!/usr/bin/env node
/**
 * Esc 中止加载后表单锁死回归测试（无浏览器环境）
 * ---------------------------------------------------------------------------
 * 缺陷：static/js/paper.js 的 submit 监听会在提交瞬间 `form[data-submitting="true"]`
 *       + `btn.disabled = true`；修复前唯一的复原路径是 `pageshow` 且要求
 *       `e.persisted === true`。用户在提交后按 Esc 中止浏览器加载时不会进入
 *       bfcache（persisted 为 false），于是按钮永久 disabled、表单永久死。
 *
 * 为什么不用 jsdom/Playwright：本项目无前端构建、无浏览器依赖，本机也未安装
 * jsdom。这里用「真实源码 + 最小 DOM 桩」：把 static/js/paper.js 原文放进 vm
 * 沙箱执行，桩只实现脚本用到的 DOM 能力，因此断言打的是真实代码，改坏任何
 * 一行真实逻辑都会 FAILED，而不是脚本自说自话。
 *
 * 运行：node tests/js/paper_escape.test.mjs
 * 对比历史版本（复现修复前失败）：
 *   P1_PAPER_JS=/tmp/paper.prefix.js node tests/js/paper_escape.test.mjs
 */

import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const SCRIPT_PATH = process.env.P1_PAPER_JS
    || fileURLToPath(new URL('../../static/js/paper.js', import.meta.url));
const source = fs.readFileSync(SCRIPT_PATH, 'utf8');

/* ------------------------------------------------------- 最小 DOM 桩 ---- */

/** 桩支持的简单选择器：`tag`、`tag[attr]`、`tag[attr="value"]`，可用逗号并列 */
const SIMPLE_SELECTOR = /^([a-zA-Z][\w-]*)?(?:\[([\w-]+)(?:="([^"]*)")?\])?$/;

let registry = [];

function matchesPart(el, part) {
    const m = SIMPLE_SELECTOR.exec(part.trim());
    assert.ok(m, '桩不支持的选择器片段: ' + part);
    const [, tag, attrName, attrValue] = m;
    if (tag && el.tagName !== tag.toUpperCase()) return false;
    if (attrName) {
        if (!el.hasAttribute(attrName)) return false;
        if (attrValue !== undefined && el.getAttribute(attrName) !== attrValue) return false;
    }
    return true;
}

function matchSelector(el, selector) {
    return selector.split(',').some((part) => matchesPart(el, part));
}

function descendantsOf(root) {
    if (root === null) return registry.slice();
    return registry.filter((el) => root.contains(el) && el !== root);
}

function querySelectorAll(selector, root) {
    return descendantsOf(root).filter((el) => matchSelector(el, selector));
}

function createElement(tagName, attributes = {}) {
    const el = {
        tagName: tagName.toUpperCase(),
        attributes: { ...attributes },
        disabled: false,
        textContent: '',
        parent: null,
        children: [],
        listeners: Object.create(null),
        classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
    };

    el.getAttribute = (name) => (Object.prototype.hasOwnProperty.call(el.attributes, name)
        ? el.attributes[name]
        : null);
    el.setAttribute = (name, value) => { el.attributes[name] = String(value); };
    el.hasAttribute = (name) => Object.prototype.hasOwnProperty.call(el.attributes, name);
    el.removeAttribute = (name) => { delete el.attributes[name]; };
    el.appendChild = (child) => { child.parent = el; el.children.push(child); return child; };
    el.contains = (node) => {
        for (let cursor = node; cursor; cursor = cursor.parent) {
            if (cursor === el) return true;
        }
        return false;
    };
    el.addEventListener = (type, fn) => {
        (el.listeners[type] ||= []).push(fn);
    };
    el.querySelectorAll = (selector) => querySelectorAll(selector, el);
    el.dispatchEvent = (event) => dispatch(el, event);

    registry.push(el);
    return el;
}

/** 派发事件：只跑该节点自己的监听器（本测试不涉及冒泡），返回 defaultPrevented */
function dispatch(target, event) {
    const ev = {
        type: event.type,
        target,
        defaultPrevented: false,
        preventDefault() { this.defaultPrevented = true; },
        stopPropagation() {},
        ...event,
    };
    const listeners = (target.listeners[ev.type] || []).slice();
    for (const fn of listeners) fn(ev);
    return ev.defaultPrevented;
}

/* --------------------------------------------------------- 测试夹具 ---- */

/**
 * 起一个干净沙箱：先建好 form/button，再真实执行 static/js/paper.js 并触发
 * DOMContentLoaded（顺序与浏览器一致：脚本拿到的是已存在的 DOM）。
 */
function createFixture(formAttrs = {}) {
    registry = [];

    const form = createElement('form', { method: 'post', action: '/login', ...formAttrs });
    const button = createElement('button', { type: 'submit' });
    form.appendChild(button);

    const document = {
        readyState: 'complete',
        listeners: Object.create(null),
        addEventListener(type, fn) { (document.listeners[type] ||= []).push(fn); },
        dispatchEvent(event) { return dispatch(document, event); },
        getElementById() { return null; },
        querySelectorAll(selector) { return querySelectorAll(selector, null); },
    };

    const window = {
        listeners: Object.create(null),
        addEventListener(type, fn) { (window.listeners[type] ||= []).push(fn); },
        dispatchEvent(event) { return dispatch(window, event); },
    };

    vm.runInNewContext(source, { document, window, Intl, Date, Array, Object, console });
    document.dispatchEvent({ type: 'DOMContentLoaded' });   // 此时 form 已在 registry 里

    return { document, window, form, button };
}

/** 提交一次，把表单推进到「提交中」锁死态；返回 defaultPrevented */
function submitForm({ form }) {
    return form.dispatchEvent({ type: 'submit' });
}

function pressKey({ document }, key) {
    return document.dispatchEvent({ type: 'keydown', key });
}

function assertStuck({ form, button }) {
    assert.equal(form.getAttribute('data-submitting'), 'true', '前置条件：data-submitting 应为 true');
    assert.equal(button.disabled, true, '前置条件：按钮应已 disabled');
    assert.equal(button.getAttribute('aria-busy'), 'true', '前置条件：aria-busy 应为 true');
}

function assertRestored({ form, button }) {
    assert.equal(button.disabled, false, '按钮应恢复可点（disabled === false）');
    assert.equal(form.hasAttribute('data-submitting'), false, 'data-submitting 属性应已移除');
    assert.equal(button.hasAttribute('aria-busy'), false, 'aria-busy 属性应已移除');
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
        console.log('✗ FAIL  ' + name + '\n        ' + error.message);
    }
}

test('提交后进入锁态：data-submitting / disabled / aria-busy 三态齐备', () => {
    const env = createFixture();
    submitForm(env);
    assertStuck(env);
});

test('Esc 中断加载后复原：keydown Escape → 按钮可点、data-submitting 与 aria-busy 移除', () => {
    const env = createFixture();
    submitForm(env);
    assertStuck(env);
    pressKey(env, 'Escape');
    assertRestored(env);
});

test('Esc 复原不调用 preventDefault（不干扰浏览器原生停止加载）', () => {
    const env = createFixture();
    submitForm(env);
    const defaultPrevented = pressKey(env, 'Escape');
    assert.equal(defaultPrevented, false, 'keydown Escape 不应 preventDefault');
});

test('反例：非 Escape 按键不复原，按钮仍 disabled', () => {
    const env = createFixture();
    submitForm(env);
    pressKey(env, 'a');
    assertStuck(env);
    assert.equal(env.button.disabled, true, '按 a 后按钮应仍 disabled');
});

test('既有语义保留：pageshow persisted === false 不复原', () => {
    const env = createFixture();
    submitForm(env);
    env.window.dispatchEvent({ type: 'pageshow', persisted: false });
    assertStuck(env);
});

test('既有语义保留：pageshow persisted === true 仍复原（bfcache 后退）', () => {
    const env = createFixture();
    submitForm(env);
    env.window.dispatchEvent({ type: 'pageshow', persisted: true });
    assertRestored(env);
});

test('边界：没有 stuck 表单时按 Esc 不抛错、无副作用', () => {
    const env = createFixture();
    assert.doesNotThrow(() => pressKey(env, 'Escape'));
    assert.equal(env.button.disabled, false, '未提交过的按钮不应被改动');
});

test('下载型表单（data-skip-submit-guard）不打锁，连续两次提交都能发出去', () => {
    // 导出数据库返回 attachment 下载，不会导航也不会触发 pageshow，
    // 一旦打上 submitting 锁就再也没有复原路径，第二次点击被静默吞掉。
    const env = createFixture({ 'data-skip-submit-guard': '' });

    assert.equal(submitForm(env), false, '第一次提交不应被 preventDefault');
    assert.equal(env.form.hasAttribute('data-submitting'), false, '下载型表单不应进入锁态');
    assert.equal(env.button.disabled, false, '下载型表单的按钮不应被禁用');

    assert.equal(submitForm(env), false, '第二次提交同样不应被拦掉');
});

/* ------------------------------------------------------------- 汇总 ---- */

const total = passed + failures.length;
console.log('\n' + passed + '/' + total + ' 用例通过' + (failures.length ? '，' + failures.length + ' 失败' : ''));
if (failures.length) {
    console.log('\n失败明细：');
    for (const failure of failures) console.log('- ' + failure.name + ': ' + failure.message);
    process.exitCode = 1;
}
