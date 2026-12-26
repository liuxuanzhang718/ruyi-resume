"""Embed only an explicitly supplied local JPEG/PNG. Do not edit, stretch or link the source."""
import struct
from xml.dom import minidom
from xml.etree import ElementTree as ET


def dimensions(data):
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return ('png',)+struct.unpack('>II',data[16:24])
    if data.startswith(b'\xff\xd8'):
        n=2
        while n+9<len(data) and data[n]==255:
            tag=data[n+1]
            if tag==255:
                n+=1
                continue
            if tag in (192,193,194,195):
                h,w=struct.unpack('>HH',data[n+5:n+9])
                return 'jpeg',w,h
            n+=2+int.from_bytes(data[n+2:n+4],'big')
    raise ValueError('照片需要是已摆正的 PNG 或 JPEG。')


def embed(files,photo):
    data=photo.read_bytes()
    if len(data)<24: raise ValueError('照片不完整。')
    ext,w,h=dimensions(data)
    if not h or not 0.4<=w/h<=1.65:
        raise ValueError('请选用单人证件照。')
    scale=min(79*12700/w,79*12700/h)
    cx,cy=round(w*scale),round(h*scale)
    left=round(524.5*12700-cx/2)
    top=round(79*12700-cy)
    name='media/portrait.'+ext
    files['word/'+name]=data
    rel='word/_rels/document.xml.rels'
    files[rel]=files[rel].replace(b'</Relationships>',(
        '<Relationship Id="rIdPortrait" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="'+name+'"/></Relationships>').encode())
    if ext=='png' and b'Extension="png"' not in files['[Content_Types].xml']:
        files['[Content_Types].xml']=files['[Content_Types].xml'].replace(b'</Types>',b'<Default Extension="png" ContentType="image/png"/></Types>')
    drawing=f'''<w:r xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
    xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
    xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"
    xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:drawing>
    <wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="10" behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1">
    <wp:simplePos x="0" y="0"/><wp:positionH relativeFrom="page"><wp:posOffset>{left}</wp:posOffset></wp:positionH>
    <wp:positionV relativeFrom="page"><wp:posOffset>{top}</wp:posOffset></wp:positionV>
    <wp:extent cx="{cx}" cy="{cy}"/><wp:wrapNone/><wp:docPr id="101" name="证件照"/>
    <wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>
    <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>
    <pic:nvPicPr><pic:cNvPr id="101" name="portrait"/><pic:cNvPicPr/></pic:nvPicPr>
    <pic:blipFill><a:blip r:embed="rIdPortrait"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>
    <pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>
    <a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>
    </pic:pic></a:graphicData></a:graphic></wp:anchor></w:drawing></w:r>'''
    xml=files['word/document.xml']
    files['word/document.xml']=xml.replace(b'</w:p>',drawing.encode()+b'</w:p>',1)
    ET.fromstring(files['word/document.xml'])


def spacing(files,mode):
    # Keep 10.5 pt text, tabs, margins and facts unchanged.
    dom=minidom.parseString(files['word/styles.xml'])
    step={'compact':292,'balanced':300,'open':352}[mode]
    for node in dom.getElementsByTagName('w:style'):
        st=node.getAttribute('w:styleId')
        if st=='Block' and mode=='open':
            sp=node.getElementsByTagName('w:spacing')[0]
            sp.setAttribute('w:after','40')
        if st in ('Place','Detail'):
            sp=node.getElementsByTagName('w:spacing')[0]
            sp.setAttribute('w:line',str(step))
            if st=='Place':
                sp.setAttribute('w:before',str({'compact':0,'balanced':0,'open':80}[mode]))
    files['word/styles.xml']=dom.toxml(encoding='UTF-8')
