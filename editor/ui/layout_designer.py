"""Structure editing for the same RML document used by the native runtime."""
from xml.etree import ElementTree as ET
from PySide6.QtCore import QMimeData, Qt, Signal
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem

WIDGET_MIME = 'application/x-nodeengine-widget'
ELEMENT_MIME = 'application/x-nodeengine-element'
CONTAINERS = {'body', 'div', 'section', 'form', 'panel', 'dialog', 'details', 'li', 'td'}
VARIANTS = ('Default', 'Accent', 'Muted', 'Warning')
THEMES = {
    'Harbor': ('#246378', '#75dfc6', '#23313e', '#f1ad80'),
    'Indigo': ('#494986', '#c3bbff', '#29293f', '#ffc893'),
    'Forest': ('#25604d', '#91e2ad', '#23382e', '#ffcb86'),
}


def tree_document(markup):
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True, insert_pis=True))
    root = ET.fromstring(markup, parser=parser)
    if root.tag != 'rml' or root.find('body') is None:
        raise ValueError('The designer needs an RML document with a body.')
    return root


def item_at(body, path):
    item = body
    for index in path:
        item = item[index]
    return item


def place_element(root, target_path, *, fragment=None, source=None, where='inside'):
    body = root.find('body')
    target = item_at(body, target_path)
    inside = where == 'inside' and target.tag in CONTAINERS
    parent_path = target_path if inside else target_path[:-1]
    parent = item_at(body, parent_path)
    if parent.tag not in CONTAINERS:
        raise ValueError('Choose a layout container or a widget inside it.')
    offset = len(parent) if inside or not target_path else target_path[-1] + (where != 'before')
    if source is None:
        element = ET.fromstring(fragment)
    else:
        if not source or parent_path[:len(source)] == source:
            raise ValueError('Choose a destination outside the selected element.')
        element = item_at(body, source)
        if element.tag in ('tab','panel','option','tr','th','td','li','summary'):
            raise ValueError('Move the whole control to keep its internal structure.')
        if source[:-1] == parent_path and source[-1] < offset:
            offset -= 1
        item_at(body,source[:-1]).remove(element)
    parent.insert(offset,element)


def apply_variant(root,path,variant):
    if variant not in VARIANTS: raise ValueError('Unknown widget variant.')
    element=item_at(root.find('body'),path)
    classes=[c for c in element.get('class','').split() if c not in ('ne-accent','ne-muted','ne-warning')]
    if variant!='Default': classes.append('ne-'+variant.lower())
    if classes: element.set('class',' '.join(classes))
    else: element.attrib.pop('class',None)


def apply_theme(root,theme):
    accent,text,surface,warning=THEMES[theme]
    head=root.find('head')
    if head is None:
        head=ET.Element('head')
        root.insert(0,head)
    style=head.find("style[@id='ne-theme']")
    if style is None: style=ET.SubElement(head,'style',id='ne-theme')
    style.set('data-theme',theme)
    style.text=(f'.card {{ background-color:{surface}; }} input.button, tab, .ne-accent {{ background-color:{accent}; }} '
                f'.notice, .ne-accent {{ color:{text}; }} .ne-muted {{ color:#a8b9bd; }} '
                f'.ne-warning {{ color:{warning}; }}')


class WidgetPalette(QTreeWidget):
    def mimeTypes(self): return [WIDGET_MIME]

    def mimeData(self,items):
        data=QMimeData()
        if items and items[0].parent() is not None:
            data.setData(WIDGET_MIME,items[0].text(0).encode())
        return data


class LayoutTree(QTreeWidget):
    dropped=Signal(object,object,str)

    def __init__(self,parent=None):
        super().__init__(parent)
        self.setHeaderLabels(['Element','ID'])
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(False)
        self.setDragDropMode(QTreeWidget.DragDropMode.DragDrop)
        self.setAccessibleName('App layout structure')
        self.setToolTip('Drop near a row edge to insert before or after. Drop in the middle to insert into a container.')

    def mimeTypes(self): return [ELEMENT_MIME,WIDGET_MIME]

    def mimeData(self,items):
        data=QMimeData()
        if items and items[0].parent() is not None:
            data.setData(ELEMENT_MIME,','.join(map(str,items[0].data(0,Qt.UserRole))).encode())
        return data

    def dragEnterEvent(self,event):
        if self.known_drag(event): event.acceptProposedAction()

    def known_drag(self,event):
        return (isinstance(event.source(),WidgetPalette) and event.mimeData().hasFormat(WIDGET_MIME)
                or event.source() is self and event.mimeData().hasFormat(ELEMENT_MIME))

    def dragMoveEvent(self,event):
        if self.known_drag(event): event.acceptProposedAction()

    def dropEvent(self,event):
        if not self.known_drag(event): return
        pos=event.position().toPoint()
        item=self.itemAt(pos) or self.topLevelItem(0)
        if item is None: return
        rect=self.visualItemRect(item)
        y=pos.y()-rect.top()
        where='before' if y<rect.height()*.25 else 'after' if y>rect.height()*.75 else 'inside'
        data=event.mimeData()
        value=(bytes(data.data(WIDGET_MIME)).decode() if data.hasFormat(WIDGET_MIME) else
               [int(n) for n in bytes(data.data(ELEMENT_MIME)).decode().split(',')])
        self.dropped.emit(value,item.data(0,Qt.UserRole),where)
        # The document change rebuilds the tree. Qt must not remove a second source row.
        event.setDropAction(Qt.CopyAction)
        event.accept()

    def load(self,body):
        self.clear()
        def add(parent,node,path):
            item=QTreeWidgetItem(parent,[node.tag,node.get('id','')])
            item.setData(0,Qt.UserRole,path)
            for i,child in enumerate(node):
                if isinstance(child.tag,str): add(item,child,[*path,i])
        add(self,body,[])
        self.expandToDepth(2)
        self.resizeColumnToContents(0)
