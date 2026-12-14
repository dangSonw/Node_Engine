for (const action of document.querySelectorAll('[ne-copy-from][ne-copy-to]')) {
    action.addEventListener('click', () => {
        const field = document.getElementById(action.getAttribute('ne-copy-from'));
        const output = document.getElementById(action.getAttribute('ne-copy-to'));
        if (field && output) output.textContent = field.value;
    });
}
for (const group of document.querySelectorAll('tabset')) {
    const tabs = Array.from(group.querySelectorAll(':scope > tab'));
    const panels = Array.from(group.querySelectorAll(':scope > panel'));
    const bar = document.createElement('div');
    bar.setAttribute('role', 'tablist');
    group.prepend(bar);
    const buttons = tabs.map((tab, index) => {
        const button = document.createElement('button');
        button.textContent = tab.textContent;
        button.type = 'button';
        button.setAttribute('role', 'tab');
        bar.append(button);
        tab.remove();
        button.onclick = () => select(index);
        button.onkeydown = event => {
            const step = event.key === 'ArrowLeft' ? -1 : event.key === 'ArrowRight' ? 1 : 0;
            if (!step && event.key !== 'Home' && event.key !== 'End') return;
            event.preventDefault();
            const next = step ? (index + step + tabs.length) % tabs.length : event.key === 'Home' ? 0 : tabs.length - 1;
            select(next);
            buttons[next].focus();
        };
        return button;
    });
    function select(index) {
        buttons.forEach((button, i) => {
            button.setAttribute('aria-selected', String(i === index));
            button.tabIndex = i === index ? 0 : -1;
        });
        panels.forEach((panel, i) => {
            panel.setAttribute('role', 'tabpanel');
            panel.hidden = i !== index;
        });
    }
    select(0);
}

for (const field of document.querySelectorAll('[ne-output]')) {
    const output = document.getElementById(field.getAttribute('ne-output'));
    if (output) {
        const update = () => { output.textContent = field.value; };
        field.addEventListener('input', update);
        update();
    }
}
for (const field of document.querySelectorAll('[ne-filter]')) {
    const items = document.getElementById(field.getAttribute('ne-filter'));
    if (!items) continue;
    const savedList = items.matches('[ne-records] ul');
    let query = '';
    const filter = item => {
        // The Edit and Delete button captions are common to every record.
        const text = savedList ? item.firstChild?.textContent ?? '' : item.textContent;
        const hidden = !!query && !text.toLocaleLowerCase().includes(query);
        if (item.hidden !== hidden) item.hidden = hidden;
    };
    // Saved rows can arrive after typing, or change in place after an edit.
    const changes = new MutationObserver(records => {
        for (const record of records) {
            if (record.type === 'characterData') {
                if (record.target.parentNode?.parentNode === items) filter(record.target.parentNode);
            } else if (record.target === items) {
                for (const item of record.addedNodes) if (item.nodeType === Node.ELEMENT_NODE) filter(item);
            }
        }
    });
    field.addEventListener('input', () => {
        query = field.value.trim().toLocaleLowerCase();
        changes.disconnect();
        for (const item of items.children) filter(item);
        if (query && savedList) {
            changes.observe(items, {childList:true, characterData:true, subtree:true});
        }
    });
}
for (const trigger of document.querySelectorAll('[ne-open]')) {
    const dialog = document.getElementById(trigger.getAttribute('ne-open'));
    if (dialog instanceof HTMLDialogElement) trigger.onclick = () => dialog.showModal();
}
for (const form of document.querySelectorAll('form[ne-form]')) {
    const result = document.getElementById(form.getAttribute('ne-form'));
    form.addEventListener('submit', event => {
        event.preventDefault();
        if (result) result.textContent = 'Valid';
    });
    form.addEventListener('input', () => { if (result) result.textContent = ''; });
}
