// 読み込み中の表示：リンクやボタンを押してから次の画面が出るまで、上に細いバーを出す
(function () {
    var bar = document.createElement('div');
    bar.id = 'sp-loading';
    bar.setAttribute('role', 'progressbar');
    bar.setAttribute('aria-label', 'Loading');
    document.body.appendChild(bar);
    var timer = null;
    function start() {
        clearTimeout(timer);
        // すぐ開く画面では出さない（0.25秒以上かかるときだけ）
        timer = setTimeout(function () { bar.className = 'on'; }, 250);
    }
    function stop() { clearTimeout(timer); bar.className = ''; }
    document.addEventListener('click', function (e) {
        var a = e.target.closest && e.target.closest('a[href]');
        if (!a || e.defaultPrevented) return;
        var href = a.getAttribute('href');
        if (!href || href.charAt(0) === '#' || href.indexOf('javascript:') === 0) return;
        if (a.target === '_blank' || a.hasAttribute('download') || href.indexOf('/backup/') === 0) return;
        if (e.metaKey || e.ctrlKey || e.shiftKey) return;
        start();
    }, false);
    document.addEventListener('submit', function (e) { if (!e.defaultPrevented) start(); }, false);
    window.addEventListener('pageshow', stop);
})();
