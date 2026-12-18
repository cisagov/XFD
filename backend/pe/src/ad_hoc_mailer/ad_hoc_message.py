"""AdHocMessage — a customizable email with arbitrary file attachments."""

# Standard Python Libraries
from email.mime.application import MIMEApplication
import mimetypes
import os.path

# Third-Party Libraries
from pe_mailer.message import Message


class AdHocMessage(Message):
    """Email message with operator-supplied subject, body, and attachments.

    Unlike PEMessage, there are no hardcoded templates and attachments are
    not assumed to be PDFs — any file type may be attached.
    """

    def __init__(
        self,
        to_addrs,
        subject,
        text_body,
        html_body,
        attachment_paths=None,
        from_addr=Message.DefaultFrom,
        cc_addrs=Message.DefaultCc,
        bcc_addrs=Message.DefaultBcc,
    ):
        """Construct an AdHocMessage and attach any supplied files."""
        Message.__init__(
            self,
            to_addrs,
            subject,
            text_body,
            html_body,
            from_addr,
            cc_addrs,
            bcc_addrs,
        )
        for path in attachment_paths or []:
            self._attach_file(path)

    def _attach_file(self, file_path):
        mime_type, _ = mimetypes.guess_type(file_path)
        if mime_type is None:
            mime_type = "application/octet-stream"
        _, sub_type = mime_type.split("/", 1)

        with open(file_path, "rb") as fh:
            # MIMEApplication applies base64 encoding automatically.
            part = MIMEApplication(fh.read(), sub_type)
        _, filename = os.path.split(file_path)
        part.add_header("Content-Disposition", "attachment", filename=filename)
        self.attach(part)
