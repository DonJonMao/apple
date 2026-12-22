"""Receipts shared by the local import entry points."""


def pending_receipt():
    # Confirmation may have stopped while opening the writer or after its commit.
    # Neither case permits claiming that zero rows were saved.
    return {"status": "publication_pending",
            "message": "有记录已提交，发布时间待确认。请重新打开工作区核对批次，保留原文件，勿换号重录。"}
