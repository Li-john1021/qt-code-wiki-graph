#pragma once
#include <QObject>
class Alpha : public QObject
{
    Q_OBJECT
signals:
    void alphaSignal();
public slots:
    void alphaSlot();
};
class Beta : public QObject
{
    Q_OBJECT
signals:
    void betaSignal();
public slots:
    void betaSlot();
};
