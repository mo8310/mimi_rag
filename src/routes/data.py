from urllib import request

from fastapi import FastAPI, APIRouter, Depends, UploadFile, File, status, Request
from fastapi.responses import JSONResponse
import aiofiles
from bson.objectid import ObjectId
import os
from controllers.processController import ProcessController
from helpers.config import get_settings, Settings
from controllers import DataController
from controllers import ProjectController
from models.enums.ResponseEnums import ResponseSignal
import logging
from .schemes.data import ProcessRequest
from models.ProjectModel import ProjectModel
from models.db_schemes import DataChunk, project, Asset
from models.ChunckModel import ChunkModel
from models.AssetModel import AssetModel
from models.enums.DataBaseEnum import DataBaseEnum  
from models.enums.AssetTypeEnum import AssetTypeEnum


logger = logging.getLogger('uvicorn.error')

data_router = APIRouter(
    prefix="/api/v1/data",
    tags=["api_v1", "data"],
)

@data_router.post("/upload/{project_id}")
async def upload_data(request: Request, project_id: str, file: UploadFile = File(...), 
                                       app_settings=Depends(get_settings)):
    
    project_model = await ProjectModel.create_instance(
        db_client= request.app.db_client
    )
    
    project = await project_model.get_project_or_create_one(
        project_id= project_id
    )
    
    
    
    data_controller = DataController()
    is_valid, result_signal = data_controller.validate_uploaded_file(file=file)
    
    if not is_valid:
        return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content={"Signal": result_signal})
    
    project_dir_path = ProjectController().get_project_path(project_id=project_id)
    file_path, file_id, _ = data_controller.generate_unique_filepath(orig_file_name=file.filename, project_id=project_id)
    
    
    try:
        async with aiofiles.open(file_path, 'wb') as f:
            while chunk := await file.read(app_settings.FILE_DEFAULT_CHUNK_SIZE):
              await f.write(chunk)
    except Exception as e:
        logger.error(f"Error occurred while saving the file: {str(e)}")
        
        
        return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content={"Signal": ResponseSignal.FILE_UPLOAD_FAILED.value, "Error": str(e)})
    
    
    
    # STORE TTHE ASSETS INTO THE DATABASE
    asset_model = await AssetModel.create_instance(db_client=request.app.db_client)
    
    asset_resource = Asset(
        asset_project_id=ObjectId(project.id),
        asset_type=AssetTypeEnum.FILE.value,
        asset_name=file_id,
        asset_size=os.path.getsize(file_path)
    )
    
    asset_record = await asset_model.create_asset(asset=asset_resource)
    

    return JSONResponse(status_code=status.HTTP_200_OK, content={"Signal": ResponseSignal.FILE_UPLOAD_SUCCESS.value, 
                                                                 "FileID": str(asset_record.id), 
                                                                 "project_id": project.project_id })



@data_router.post("/process/{project_id}")
async def process_endpoint(request: Request, project_id: str, process_request: ProcessRequest):
    
    file_id = process_request.file_id 
    chunk_size = process_request.chunk_size
    overlap_size = process_request.overlap_size
    do_reset = process_request.do_reset
    
    project_model = await ProjectModel.create_instance(
        db_client= request.app.db_client 
    )
    
    project = await project_model.get_project_or_create_one(
        project_id= project_id
    )
    
    process_controller = ProcessController(project_id=project_id)
    
    try:
        file_chunks = process_controller.process_file_content(
            file_id=file_id,
            chunk_size=chunk_size,
            overlap_size=overlap_size
        )
    except (FileNotFoundError, ValueError) as exc:
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"Signal": ResponseSignal.PROCESSING_FAILED.value, "Error": str(exc)}
        )
    
    if file_chunks is None or len(file_chunks) == 0:
        return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content={"Signal": ResponseSignal.PROCESSING_FAILED.value})
    
    
     
    
    file_chunks_records = [
        DataChunk(
            chunk_text=chunk.page_content,
            chunk_metadata=chunk.metadata,
            chunk_order=i+1,
            chunk_project_id=ObjectId(project.id), 
            
        ) 
        for i, chunk in enumerate(file_chunks)
        
    ]
    chunk_model = await ChunkModel.create_instance(db_client=request.app.db_client)
    
    
    if do_reset ==1:
        _ = await chunk_model.delete_chunks_by_project_id(project_id=ObjectId(project.id))
        
        
    no_records = await chunk_model.insert_many_chunks(chunks=file_chunks_records)
    
    return JSONResponse(
        content={"Signal": ResponseSignal.PROCESSING_SUCCESS.value,
                 "NoOfChunks": no_records})  

