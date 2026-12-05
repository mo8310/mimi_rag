
import os
import logging

import aiofiles
from bson import ObjectId
from fastapi import APIRouter, Depends, UploadFile, File, status, Request
from fastapi.responses import JSONResponse

from controllers.processController import ProcessController
from controllers import DataController, ProjectController
from helpers.config import get_settings
from models.enums.ResponseEnums import ResponseSignal
from models.enums.AssetTypeEnum import AssetTypeEnum
from models.db_schemes import DataChunk, Asset
from models.ProjectModel import ProjectModel
from models.AssetModel import AssetModel
from models.ChunckModel import ChunkModel
from .schemes.data import ProcessRequest


logger = logging.getLogger("uvicorn.error")

data_router = APIRouter(
    prefix="/api/v1/data",
    tags=["api_v1", "data"],
)


@data_router.post("/upload/{project_id}")
async def upload_data(
    request: Request,
    project_id: str,
    file: UploadFile = File(...),
    app_settings=Depends(get_settings)
):

    project_model = await ProjectModel.create_instance(
        db_client=request.app.db_client
    )

    project = await project_model.get_project_or_create_one(
        project_id=project_id
    )

    data_controller = DataController()

    is_valid, result_signal = data_controller.validate_uploaded_file(
        file=file
    )

    if not is_valid:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"Signal": result_signal}
        )

    file_path, file_id, _ = data_controller.generate_unique_filepath(
        orig_file_name=file.filename,
        project_id=project_id
    )

    try:
        async with aiofiles.open(file_path, "wb") as f:
            while chunk := await file.read(
                app_settings.FILE_DEFAULT_CHUNK_SIZE
            ):
                await f.write(chunk)

    except Exception as e:
        logger.error(f"Error occurred while saving the file: {str(e)}")

        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "Signal": ResponseSignal.FILE_UPLOAD_FAILED.value,
                "Error": str(e)
            }
        )

    # Store file information in MongoDB
    asset_model = await AssetModel.create_instance(
        db_client=request.app.db_client
    )

    asset_resource = Asset(
        asset_project_id=ObjectId(str(project.id)),
        asset_type=AssetTypeEnum.FILE.value,
        asset_name=file_id,
        asset_size=os.path.getsize(file_path)
    )

    await asset_model.create_asset(asset=asset_resource)

    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "Signal": ResponseSignal.FILE_UPLOAD_SUCCESS.value,
            "FileID": file_id
        }
    )


@data_router.post("/process/{project_id}")
async def process_endpoint(
    request: Request,
    project_id: str,
    process_request: ProcessRequest
):

    chunk_size = process_request.chunk_size
    overlap_size = process_request.overlap_size
    do_reset = process_request.do_reset

    project_model = await ProjectModel.create_instance(
        db_client=request.app.db_client
    )

    project = await project_model.get_project_or_create_one(
        project_id=project_id
    )

    asset_model = await AssetModel.create_instance(
        db_client=request.app.db_client
    )

    
    project_object_id = ObjectId(str(project.id))

    # Get requested file or all project files
    if process_request.file_id and process_request.file_id != "string":

        asset_record = await asset_model.get_asset_record(
            asset_project_id=project_object_id,
            asset_name=process_request.file_id
        )
        
        if not asset_record:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={
                    "Signal": ResponseSignal.FILE_ID_ERROR.value,
                    "Error": f"File not found: {process_request.file_id}"
                }
            )
            
            
        project_file_ids = {asset_record.id: asset_record.asset_name}

    else:

        asset_model = await AssetModel.create_instance(
            db_client=request.app.db_client
        )

        project_files = await asset_model.get_all_project_assets(
            asset_project_id=project_object_id,
            asset_type=AssetTypeEnum.FILE.value
        )

        project_file_ids = {
            record.id: record.asset_name
            for record in (project_files or [])
        }

    if not project_file_ids:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={
                "Signal": ResponseSignal.NO_FILES_ERROR.value
            }
        )

    process_controller = ProcessController(
        project_id=project_id
    )

    chunk_model = await ChunkModel.create_instance(
        db_client=request.app.db_client
    )

    # Reset existing chunks if requested
    if do_reset == 1:
        await chunk_model.delete_chunks_by_project_id(
            project_id=project_object_id
        )

    no_records = 0
    no_files = 0

    # One sequence for all files in this processing request
    global_chunk_order = 1

    for asset_id, file_id in project_file_ids.items():

        try:
            file_chunks = process_controller.process_file_content(
                file_id=file_id,
                chunk_size=chunk_size,
                overlap_size=overlap_size
            )

        except (FileNotFoundError, ValueError) as e:
            logger.error(
                f"Error processing file {file_id}: {str(e)}"
            )

            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={
                    "Signal": ResponseSignal.PROCESSING_FAILED.value,
                    "Error": str(e),
                    "FileID": file_id
                }
            )

        except Exception as e:
            logger.exception(
                f"Unexpected error processing file {file_id}"
            )

            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content={
                    "Signal": ResponseSignal.PROCESSING_FAILED.value,
                    "Error": str(e),
                    "FileID": file_id
                }
            )

        if not file_chunks:
            logger.error(
                f"No chunks generated for file: {file_id}"
            )

            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={
                    "Signal": ResponseSignal.PROCESSING_FAILED.value,
                    "FileID": file_id
                }
            )

        file_chunks_records = []

        for chunk in file_chunks:

            file_chunks_records.append(
                DataChunk(
                    chunk_text=chunk.page_content,
                    chunk_metadata=chunk.metadata,
                    chunk_order=global_chunk_order,
                    chunk_project_id=project_object_id,
                    chunk_asset_id=asset_id
                )
            )

            global_chunk_order += 1

        inserted_records = await chunk_model.insert_many_chunks(
            chunks=file_chunks_records
        )

        no_records += inserted_records
        no_files += 1

    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "Signal": ResponseSignal.PROCESSING_SUCCESS.value,
            "NoOfChunks": no_records,
            "ProcessedFiles": no_files
        }
    )




# from urllib import request

# from fastapi import FastAPI, APIRouter, Depends, UploadFile, File, status, Request
# from fastapi.responses import JSONResponse
# import aiofiles
# from bson.objectid import ObjectId
# import os
# from controllers.processController import ProcessController
# from helpers.config import get_settings, Settings
# from controllers import DataController
# from controllers import ProjectController
# from models.enums.ResponseEnums import ResponseSignal
# import logging
# from .schemes.data import ProcessRequest
# from models.ProjectModel import ProjectModel
# from models.db_schemes import DataChunk, project, Asset
# from models.ChunckModel import ChunkModel
# from models.AssetModel import AssetModel
# from models.enums.DataBaseEnum import DataBaseEnum  
# from models.enums.AssetTypeEnum import AssetTypeEnum
# from bson import ObjectId
# from fastapi.responses import JSONResponse
# from fastapi import status

# logger = logging.getLogger('uvicorn.error')

# data_router = APIRouter(
#     prefix="/api/v1/data",
#     tags=["api_v1", "data"],
# )

# @data_router.post("/upload/{project_id}")
# async def upload_data(request: Request, project_id: str, file: UploadFile = File(...), 
#                                        app_settings=Depends(get_settings)):
    
#     project_model = await ProjectModel.create_instance(
#         db_client= request.app.db_client
#     )
    
#     project = await project_model.get_project_or_create_one(
#         project_id= project_id
#     )
    
    
    
#     data_controller = DataController()
#     is_valid, result_signal = data_controller.validate_uploaded_file(file=file)
    
#     if not is_valid:
#         return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content={"Signal": result_signal})
    
#     project_dir_path = ProjectController().get_project_path(project_id=project_id)
#     file_path, file_id, _ = data_controller.generate_unique_filepath(orig_file_name=file.filename, project_id=project_id)
    
    
#     try:
#         async with aiofiles.open(file_path, 'wb') as f:
#             while chunk := await file.read(app_settings.FILE_DEFAULT_CHUNK_SIZE):
#               await f.write(chunk)
#     except Exception as e:
#         logger.error(f"Error occurred while saving the file: {str(e)}")
        
        
#         return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content={"Signal": ResponseSignal.FILE_UPLOAD_FAILED.value, "Error": str(e)})
    
    
    
#     # STORE TTHE ASSETS INTO THE DATABASE
#     asset_model = await AssetModel.create_instance(db_client=request.app.db_client)
    
#     asset_resource = Asset(
#         asset_project_id=ObjectId(str(project.id)),
#         asset_type=AssetTypeEnum.FILE.value,
#         asset_name=file_id,
#         asset_size=os.path.getsize(file_path)
#     )
    
#     asset_record = await asset_model.create_asset(asset=asset_resource)
    

#     return JSONResponse(status_code=status.HTTP_200_OK, content={"Signal": ResponseSignal.FILE_UPLOAD_SUCCESS.value, 
#                                                                  "FileID": str(asset_record.id), 
#                                                                  })



# @data_router.post("/process/{project_id}")
# async def process_endpoint(request: Request, project_id: str, process_request: ProcessRequest):
    
    
#     chunk_size = process_request.chunk_size
#     overlap_size = process_request.overlap_size
#     do_reset = process_request.do_reset
    
#     project_model = await ProjectModel.create_instance(
#         db_client= request.app.db_client 
#     )
    
#     project = await project_model.get_project_or_create_one(
#         project_id= project_id
#     )


#     projct_file_ids = []
    
#     if process_request.file_id and process_request.file_id != "string":
#         projct_file_ids = [process_request.file_id]
#     else:
#         asset_model = await AssetModel.create_instance(
#             db_client=request.app.db_client)
        
#         project_files = await asset_model.get_all_project_assets(
#             asset_project_id=ObjectId(str(project.id)),
#             asset_type=AssetTypeEnum.FILE.value
#         )
        
#         projct_file_ids = [
#             record["asset_name"] 
#             for record in (project_files or [])
            
#         ]
        
#     if not projct_file_ids:
#         return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST,
#                             content={
#                                 "Signal": ResponseSignal.NO_FILES_ERROR.value
#                                 })    
         
#     process_controller = ProcessController(project_id=project_id)
    
#     no_records = 0
#     no_files = 0
    
#     chunk_model = await ChunkModel.create_instance(db_client=request.app.db_client)
    
#     if do_reset ==1:
#         _ = await chunk_model.delete_chunks_by_project_id(project_id=ObjectId(project.id))
    
#     for file_id in projct_file_ids:
        
#         file_content = process_controller.get_file_content(file_id=file_id)
        
#         if file_content is None:
#             logger.error(f"File content is None for file_id: {file_id}")
#             continue
        
#         file_chunks = process_controller.process_file_content(
#                 file_content=file_content,
#                 file_id=file_id,
#                 chunk_size=chunk_size,
#                 overlap_size=overlap_size
#             )
    
        
#         if file_chunks is None or len(file_chunks) == 0:
#             return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content={"Signal": ResponseSignal.PROCESSING_FAILED.value})
        
        
        
        
#         file_chunks_records = [
#             DataChunk(
#                 chunk_text=chunk.page_content,
#                 chunk_metadata=chunk.metadata,
#                 chunk_order=i+1,
#                 chunk_project_id=ObjectId(project.id), 
                
#             ) 
#             for i, chunk in enumerate(file_chunks)
            
#         ]
        
          
#         no_records  += await chunk_model.insert_many_chunks(chunks=file_chunks_records)
#         no_files += 1
    
    
    
#     return JSONResponse(
#         content={"Signal": ResponseSignal.PROCESSING_SUCCESS.value,
#                  "NoOfChunks": no_records,
#                  "ProcessedFiles": no_files}) 


