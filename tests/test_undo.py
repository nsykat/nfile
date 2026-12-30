from nfile.ops.undo import UndoRecord, UndoStack


def test_undo_redo_stack():
    st = UndoStack(max_items=2)
    assert not st.can_undo()
    assert not st.can_redo()

    r1 = UndoRecord(kind="rename", label="Rename A", pairs=[("file:///a", "file:///b")])
    r2 = UndoRecord(kind="mkdir", label="New Folder", pairs=[("", "file:///d")])
    r3 = UndoRecord(kind="copy", label="Copy 1", pairs=[("file:///x", "file:///y")])
    st.push(r1)
    st.push(r2)
    st.push(r3)  # evicts r1

    assert st.peek_undo_label() == "Copy 1"
    popped = st.pop_undo()
    assert popped == r3
    assert st.can_redo()
    assert st.peek_redo_label() == "Copy 1"
    assert st.pop_redo() == r3
    assert st.pop_undo() == r3
    assert st.pop_undo() == r2
    assert st.pop_undo() is None
