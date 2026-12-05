from enum import Enum

class ResponseSignal(Enum):
    FILE_UPLOAD_SUCCESS = "Success"
    FILE_UPLOAD_FAILED = "File upload failed"
    FILE_TYPE_NOT_SUPPORTED = "File type not allowed"
    FILE_SIZE_EXCEEDED = "File size exceeds maximum allowed size"
    FILE_VALIDATION_SUCCESS = "File is valid"
    PROCESSING_SUCCESS = "File processing completed successfully"
    PROCESSING_FAILED = "File processing failed"
    NO_FILES_ERROR = "No files found"
    FILE_ID_ERROR = "no file founded with this id"