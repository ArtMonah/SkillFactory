const vscode = require('vscode');

const notebookPath = '/Project_Practice_1/Practice_Project_First_(Jupyter Notebook).ipynb';

function isCanopyNotebook(editor) {
    return editor?.notebook.notebookType === 'jupyter-notebook' &&
        editor.notebook.uri.path.endsWith(notebookPath);
}

async function setCodeVisibility(editor, visible) {
    if (!isCanopyNotebook(editor)) {
        return;
    }

    const ranges = editor.notebook.getCells()
        .filter(cell => cell.kind === vscode.NotebookCellKind.Code)
        .map(cell => ({ start: cell.index, end: cell.index + 1 }));

    if (ranges.length > 0) {
        const command = visible
            ? 'notebook.cell.expandCellInput'
            : 'notebook.cell.collapseCellInput';
        await vscode.commands.executeCommand(command, {
            document: editor.notebook.uri,
            ranges,
        });
    }
}

function activate(context) {
    const restoredEditors = new WeakSet();

    async function updateEditor(editor) {
        await vscode.commands.executeCommand(
            'setContext', 'canopyNotebook.active', !!isCanopyNotebook(editor),
        );
        if (isCanopyNotebook(editor) && !restoredEditors.has(editor)) {
            restoredEditors.add(editor);
            await setCodeVisibility(editor, false);
        }
    }

    function onActiveEditor(editor) {
        updateEditor(editor).catch(console.error);
    }

    context.subscriptions.push(
        vscode.commands.registerCommand('canopyNotebook.hideCode', () =>
            setCodeVisibility(vscode.window.activeNotebookEditor, false)),
        vscode.commands.registerCommand('canopyNotebook.showCode', () =>
            setCodeVisibility(vscode.window.activeNotebookEditor, true)),
        vscode.window.onDidChangeActiveNotebookEditor(onActiveEditor),
    );
    onActiveEditor(vscode.window.activeNotebookEditor);
}

module.exports = { activate };
