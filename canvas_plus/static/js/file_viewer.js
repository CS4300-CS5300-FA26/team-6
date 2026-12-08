// Shrinks a syllabus file viewer to fit one of our own short messages (courses/file_message.html).
// Without it the box just stays full size. Load events don't bubble, so listen in the capture phase.
(() => {
    function fitFileMessage(frame) {
        const page = frame.contentDocument?.body;
        if (page?.classList.contains('file-message')) {
            frame.style.height = `${page.scrollHeight}px`;
        }
    }

    document.addEventListener('load', (event) => {
        const frame = event.target;
        if (!(frame instanceof HTMLIFrameElement) || !frame.closest('.file-viewer')) return;
        fitFileMessage(frame);
    }, true);

    for (const frame of document.querySelectorAll('.file-viewer iframe')) {
        if (frame.contentDocument?.readyState === 'complete') fitFileMessage(frame);
    }
})();
